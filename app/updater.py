"""One queue for every history request. Holdings first, then the stalest stock.

Backfill runs only when nothing is due. Each Futu request is followed by a pause.
Prices are stored unadjusted; split/dividend factors are kept beside them and
applied on read. If an overlapping close still changed, the stock is downloaded again.
"""

from __future__ import annotations

import threading
import time

from .futu_client import FutuError
from .util import date_str, days_ago


def closes_changed(old_rows: list[dict], new_rows: list[dict]) -> bool:
    """True when a stored close, other than the newest bar, no longer matches."""
    if len(old_rows) < 3 or not new_rows:
        return False
    newest = old_rows[-1]["ts"]
    previous = {
        row["ts"]: row["c"]
        for row in old_rows
        if row["ts"] != newest and row.get("c") is not None
    }
    for row in new_rows:
        old = previous.get(row["ts"])
        new = row.get("c")
        if old is None or new is None:
            continue
        if abs(float(old) - float(new)) > max(0.001, abs(float(old)) * 1e-4):
            return True
    return False


def pick_due(stocks: list[dict], now: float, interval: float, blocked: dict) -> dict | None:
    due = []
    for stock in stocks:
        if not stock.get("monitored"):
            continue
        if blocked.get(stock["code"], 0) > now:
            continue
        last = stock.get("last_update") or 0
        if now - last >= interval or stock.get("price_mode", "raw") != "raw":
            due.append(stock)
    due.sort(key=lambda stock: (0 if stock.get("holding") else 1, stock.get("last_update") or 0))
    return due[0] if due else None


def pick_backfill(stocks: list[dict], now: float, blocked: dict) -> dict | None:
    pending = []
    for stock in stocks:
        if not stock.get("monitored") or stock.get("backfilled_1m"):
            continue
        if blocked.get(stock["code"], 0) > now:
            continue
        pending.append(stock)
    pending.sort(key=lambda stock: (0 if stock.get("holding") else 1, stock.get("last_update") or 0))
    return pending[0] if pending else None


class Updater:
    def __init__(self, client, store, config):
        self.client = client
        self.store = store
        self.config = config
        self._stop = threading.Event()
        self._thread = None
        self._job = None
        self._fail_until: dict[str, float] = {}
        self._acc_left: list[dict] = []
        self._holding_found: set[str] = set()
        self._holding_ts = 0.0
        self._quota_ts = 0.0
        self._cover_skip: set[str] = set()
        self._dropped: set[str] = set()
        self.status = {
            "task": "",
            "last_error": "",
            "last_ok": None,
            "quota": None,
        }

    def snapshot(self) -> dict:
        out = dict(self.status)
        job = self._job
        if job:
            request = job.get("request")
            rows = 0 if request is None else len(request.rows)
            started = float(job.get("started") or time.time())
            elapsed = max(0.0, time.time() - started)
            out["job"] = {
                "code": job.get("code"),
                "phase": job.get("phase"),
                "rows": rows,
                "elapsed": round(elapsed, 1),
                "rate": round(rows / elapsed, 1) if elapsed >= 0.5 and rows else 0,
            }
        else:
            out["job"] = None
        out["blocked"] = [code for code, until in self._fail_until.items() if until > time.time()]
        return out

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="market-updater", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)

    def _loop(self) -> None:
        while not self._stop.is_set():
            if not self.client.connected:
                self.status["task"] = ""
                self._stop.wait(0.3)
                continue
            try:
                worked = self._step()
            except Exception as exc:
                self.status["last_error"] = str(exc)
                self.status["task"] = ""
                if self._job:
                    code = self._job.get("code")
                    if code:
                        self._fail_until[code] = time.time() + 60
                        try:
                            self.store.mark_updated(code)
                        except Exception:
                            pass
                    self._job = None
                self._stop.wait(1.0)
                continue
            self._stop.wait(0.6 if worked else 1.0)

    def _interval(self) -> float:
        minutes = self.config.data.get("update_interval_minutes") or 15
        try:
            minutes = float(minutes)
        except (TypeError, ValueError):
            minutes = 15
        return max(60.0, minutes * 60)

    def _step(self) -> bool:
        if self._job:
            return self._advance()
        if self._acc_left:
            return self._holding_account()
        now = time.time()
        stocks = self.store.stocks()
        cover = self._next_cover(now)
        if cover:
            self._start_cover(cover)
            return self._advance()
        due = pick_due(stocks, now, self._interval(), self._fail_until)
        if due:
            self._start_update(due)
            return self._advance()
        if now - self._holding_ts > 60:
            return self._begin_holdings()
        pending = pick_backfill(stocks, now, self._fail_until)
        if pending:
            if self._start_backfill(pending):
                return self._advance()
            return False
        if now - self._quota_ts > 300:
            self.status["quota"] = self.client.quota()
            self._quota_ts = now
            self.status["last_error"] = ""
            return True
        return False

    def _refresh_rehab(self, stock: dict) -> None:
        code = stock["code"]
        fresh = time.time() - (stock.get("rehab_ts") or 0) < 12 * 3600
        if stock.get("price_mode") == "raw" and fresh:
            return
        events = self.client.rehab(code)
        self.store.set_rehab(code, events)
        if stock.get("price_mode") == "raw":
            return
        # Rows saved before raw prices were forward-adjusted; drop what no longer matches.
        self.store.delete_candles(code, "1d")
        first_minute = self.store.bounds(code, "1m")["first"]
        if first_minute and any(ex_ts > int(first_minute) for ex_ts, _, _ in events):
            self.store.delete_candles(code, "1m")
            self.store.set_backfilled(code, False)
        self.store.set_price_mode(code, "raw")

    def _start_update(self, stock: dict) -> None:
        code = stock["code"]
        self._refresh_rehab(stock)
        last = self.store.bounds(code, "1d")["last"]
        start = "1990-01-01" if not last else date_str(int(last) - 5 * 86400)
        self._job = {
            "code": code,
            "phase": "1d",
            "mode": "update",
            "request": self.client.open_history(code, "1d", start),
            "restarted": False,
            "started": time.time(),
        }
        self.status["task"] = f"{code} 日线"

    def _start_backfill(self, stock: dict) -> bool:
        code = stock["code"]
        first = self.store.bounds(code, "1m")["first"]
        if not first:
            # The regular update brings the recent week first; backfill continues from there.
            self._fail_until[code] = time.time() + 300
            return False
        end = date_str(int(first) - 86400)
        start = date_str(int(first) - 30 * 86400)
        target = (self.config.data.get("coverage_start") or "").strip()
        if target and start < target:
            start = target
        if start >= end:
            self.store.set_backfilled(code, True)
            return False
        self._job = {
            "code": code,
            "phase": "backfill",
            "mode": "backfill",
            "request": self.client.open_history(code, "1m", start, end),
            "restarted": False,
            "before": first,
            "started": time.time(),
        }
        self.status["task"] = f"{code} 补1分钟历史"
        return True

    def _advance(self) -> bool:
        job = self._job
        if job.get("code") in self._dropped:
            self._dropped.discard(job["code"])
            self._job = None
            self.status["task"] = ""
            return True
        job["request"].fetch_page()
        if job.get("code") in self._dropped:
            self._dropped.discard(job["code"])
            self._job = None
            self.status["task"] = ""
            return True
        if not job["request"].finished:
            return True
        rows = job["request"].rows
        code = job["code"]
        phase = job["phase"]
        if phase == "1d":
            old = self.store.raw_candles(code, "1d")
            if closes_changed(old, rows) and not job["restarted"]:
                self.store.delete_candles(code)
                self.store.set_backfilled(code, False)
                job["restarted"] = True
                job["request"] = self.client.open_history(code, "1d", "1990-01-01")
                self.status["task"] = f"{code} 复权变化，重新下载"
                return True
            self.store.upsert_candles(code, "1d", rows)
            last = self.store.bounds(code, "1m")["last"]
            start = days_ago(7) if not last else date_str(int(last))
            job["phase"] = "1m"
            job["started"] = time.time()
            job["request"] = self.client.open_history(code, "1m", start)
            self.status["task"] = f"{code} 1分钟"
            return True
        if phase == "1m":
            old = self.store.raw_candles(code, "1m")
            if closes_changed(old, rows) and not job["restarted"]:
                self.store.delete_candles(code)
                self.store.set_backfilled(code, False)
                job["restarted"] = True
                job["phase"] = "1d"
                job["request"] = self.client.open_history(code, "1d", "1990-01-01")
                self.status["task"] = f"{code} 复权变化，重新下载"
                return True
            self.store.upsert_candles(code, "1m", rows)
            self.store.mark_updated(code)
            self._job = None
            self.status["task"] = ""
            self.status["last_ok"] = time.time()
            self.status["last_error"] = ""
            return True
        if phase == "cover":
            self._finish_cover(code, rows)
            self._job = None
            self.status["task"] = ""
            self.status["last_ok"] = time.time()
            self.status["last_error"] = ""
            return True
        before = job.get("before")
        if not rows:
            self.store.set_backfilled(code, True)
        else:
            self.store.upsert_candles(code, "1m", rows)
            after = self.store.bounds(code, "1m")["first"]
            if before is not None and after is not None and int(after) >= int(before):
                self.store.set_backfilled(code, True)
        self._job = None
        self.status["task"] = ""
        self.status["last_ok"] = time.time()
        return True

    def drop(self, code: str) -> None:
        """Stop a download for this code so deleted bars are not written back."""
        self._dropped.add(code)
        self._cover_skip.discard(code)
        self._fail_until.pop(code, None)
        if self._job and self._job.get("code") == code:
            self._job = None
            self.status["task"] = ""

    def set_coverage(self, start: str, end: str) -> dict:
        """Remember the daily range the user wants, and fill any stock that starts later."""
        start = (start or "").strip()[:10]
        end = (end or "").strip()[:10]
        if start and end and start > end:
            raise ValueError("开始日期不能晚于结束日期")
        self.config.data["coverage_start"] = start
        self.config.data["coverage_end"] = end
        self.config.save()
        self._cover_skip.clear()
        if start:
            for stock in self.store.stocks(monitored_only=True):
                minute = self.store.bounds(stock["code"], "1m")
                if minute.get("first") and date_str(int(minute["first"])) > start:
                    self.store.set_backfilled(stock["code"], False)
        return {"start": start, "end": end}

    def _next_cover(self, now: float) -> dict | None:
        start = (self.config.data.get("coverage_start") or "").strip()
        if not start:
            return None
        for stock in self.store.stocks(monitored_only=True):
            code = stock["code"]
            if code in self._cover_skip or self._fail_until.get(code, 0) > now:
                continue
            day = self.store.bounds(code, "1d")
            if not day.get("first") or date_str(int(day["first"])) > start:
                return stock
        return None

    def _start_cover(self, stock: dict) -> None:
        code = stock["code"]
        start = self.config.data.get("coverage_start") or "1990-01-01"
        first = self.store.bounds(code, "1d").get("first")
        end = date_str(int(first) - 86400) if first else (self.config.data.get("coverage_end") or None)
        self._job = {
            "code": code,
            "phase": "cover",
            "mode": "cover",
            "request": self.client.open_history(code, "1d", start, end),
            "restarted": False,
            "started": time.time(),
            "previous_first": first,
        }
        self.status["task"] = f"{code} 补日线到 {start}"

    def _finish_cover(self, code: str, rows: list[dict]) -> None:
        previous = (self._job or {}).get("previous_first")
        if rows:
            self.store.upsert_candles(code, "1d", rows)
        after = self.store.bounds(code, "1d").get("first")
        target = (self.config.data.get("coverage_start") or "").strip()
        reached = bool(after) and date_str(int(after)) <= target
        stuck = previous is not None and after is not None and int(after) >= int(previous)
        if not rows or reached or stuck:
            self._cover_skip.add(code)

    def _begin_holdings(self) -> bool:
        try:
            self._acc_left = list(self.client.accounts())
        except FutuError as exc:
            self.status["last_error"] = str(exc)
            self._holding_ts = time.time()
            self._acc_left = []
            return True
        self._holding_found = set()
        if not self._acc_left:
            self.store.set_holdings(set())
            self._holding_ts = time.time()
            return True
        return self._holding_account()

    def _holding_account(self) -> bool:
        if not self._acc_left:
            self.store.set_holdings(self._holding_found)
            self._holding_ts = time.time()
            return True
        account = self._acc_left.pop(0)
        env = account.get("trd_env")
        acc_id = account.get("acc_id")
        if env in ("SIMULATE", "REAL") and acc_id:
            try:
                for pos in self.client.positions(env, acc_id):
                    qty = pos.get("qty") or 0
                    code = pos.get("code")
                    try:
                        held = abs(float(qty)) > 0
                    except (TypeError, ValueError):
                        held = False
                    if code and held:
                        self._holding_found.add(code)
                        self.store.upsert_stock(code, pos.get("stock_name"))
            except FutuError as exc:
                self.status["last_error"] = str(exc)
        if not self._acc_left:
            self.store.set_holdings(self._holding_found)
            self._holding_ts = time.time()
        self.status["task"] = "同步持仓"
        return True

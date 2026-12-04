"""SQLite storage for candles, watchlist flags, orders and backtest fit."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

import numpy as np

from .util import as_float, month_start, week_start

ROOT = Path(__file__).resolve().parent.parent

SCHEMA = """
CREATE TABLE IF NOT EXISTS candles (
  code TEXT NOT NULL,
  k TEXT NOT NULL,
  ts INTEGER NOT NULL,
  o REAL, h REAL, l REAL, c REAL, v REAL, turnover_rate REAL,
  PRIMARY KEY (code, k, ts)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS stocks (
  code TEXT PRIMARY KEY,
  name TEXT,
  monitored INTEGER NOT NULL DEFAULT 0,
  holding INTEGER NOT NULL DEFAULT 0,
  last_update INTEGER,
  backfilled_1m INTEGER NOT NULL DEFAULT 0,
  lot_size INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS orders_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  code TEXT,
  side TEXT,
  qty REAL,
  price REAL,
  order_type TEXT,
  trd_env TEXT,
  acc_id TEXT,
  order_id TEXT,
  reason TEXT,
  status TEXT,
  source TEXT
);

CREATE TABLE IF NOT EXISTS fit_results (
  code TEXT NOT NULL,
  k TEXT NOT NULL,
  strategy TEXT NOT NULL,
  state TEXT NOT NULL,
  ret REAL,
  win_rate REAL,
  avg_win REAL,
  avg_loss REAL,
  max_dd REAL,
  n_trades INTEGER,
  expectancy REAL,
  too_few INTEGER,
  sample TEXT,
  params TEXT,
  updated INTEGER,
  pick_score REAL,
  PRIMARY KEY (code, k, strategy, state)
);

CREATE TABLE IF NOT EXISTS auto_rules (
  code TEXT NOT NULL,
  strategy TEXT NOT NULL,
  k TEXT NOT NULL DEFAULT '1d',
  enabled INTEGER NOT NULL DEFAULT 0,
  trd_env TEXT NOT NULL DEFAULT 'SIMULATE',
  acc_id TEXT,
  last_signal_ts INTEGER,
  spec TEXT,
  label TEXT,
  PRIMARY KEY (code, strategy, k)
);

CREATE TABLE IF NOT EXISTS rehab (
  code TEXT NOT NULL,
  ex_ts INTEGER NOT NULL,
  a REAL NOT NULL,
  b REAL NOT NULL,
  PRIMARY KEY (code, ex_ts)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS anchors (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL,
  k TEXT NOT NULL,
  spec TEXT NOT NULL,
  label TEXT,
  start_ts INTEGER NOT NULL,
  start_price REAL,
  created INTEGER NOT NULL,
  source TEXT,
  note TEXT,
  active INTEGER NOT NULL DEFAULT 1
);
"""

MIGRATIONS = [
    "ALTER TABLE auto_rules ADD COLUMN spec TEXT",
    "ALTER TABLE auto_rules ADD COLUMN label TEXT",
    "ALTER TABLE fit_results ADD COLUMN params TEXT",
    "ALTER TABLE stocks ADD COLUMN price_mode TEXT NOT NULL DEFAULT 'qfq'",
    "ALTER TABLE stocks ADD COLUMN rehab_ts INTEGER",
    "ALTER TABLE fit_results ADD COLUMN pick_score REAL",
    "ALTER TABLE stocks ADD COLUMN allow_short INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE stocks ADD COLUMN short_ok INTEGER",
    "ALTER TABLE stocks ADD COLUMN short_fee_rate REAL",
]

DERIVED = {
    "5m": ("1m", 5),
    "15m": ("1m", 15),
    "30m": ("1m", 30),
    "1h": ("1m", 60),
    "1w": ("1d", "week"),
    "1mo": ("1d", "month"),
}


def resample(rows: list[dict], rule) -> list[dict]:
    if not rows:
        return []
    groups: dict[int, list] = {}
    order: list[int] = []
    for row in rows:
        if isinstance(rule, int):
            size = rule * 60
            key = int(row["ts"]) - (int(row["ts"]) % size)
        elif rule == "week":
            key = week_start(row["ts"])
        else:
            key = month_start(row["ts"])
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(row)
    out = []
    for key in order:
        group = groups[key]
        out.append({
            "ts": key,
            "o": group[0]["o"],
            "h": max(item["h"] for item in group),
            "l": min(item["l"] for item in group),
            "c": group[-1]["c"],
            "v": sum((item["v"] or 0) for item in group),
            "turnover_rate": group[-1]["turnover_rate"],
        })
    return out


class Store:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else ROOT / "data" / "market.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._factor_cache: dict = {}
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)
        for statement in MIGRATIONS:
            try:
                self._conn.execute(statement)
            except sqlite3.OperationalError:
                pass
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def upsert_candles(self, code: str, k: str, rows: list[dict]) -> int:
        if k not in ("1m", "1d"):
            raise ValueError("only 1m and 1d are stored")
        payload = []
        for row in rows:
            ts = int(row["ts"])
            payload.append((
                code, k, ts,
                as_float(row.get("o")), as_float(row.get("h")), as_float(row.get("l")),
                as_float(row.get("c")), as_float(row.get("v")), as_float(row.get("turnover_rate")),
            ))
        if not payload:
            return 0
        with self._lock:
            self._conn.executemany(
                """INSERT INTO candles (code, k, ts, o, h, l, c, v, turnover_rate)
                   VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(code, k, ts) DO UPDATE SET
                     o=excluded.o, h=excluded.h, l=excluded.l, c=excluded.c,
                     v=excluded.v, turnover_rate=excluded.turnover_rate""",
                payload,
            )
            self._conn.commit()
        return len(payload)

    def drop_history(self, code: str) -> None:
        """Remove stored bars and the fit computed from them."""
        with self._lock:
            self._conn.execute("DELETE FROM candles WHERE code=?", (code,))
            self._conn.execute("DELETE FROM fit_results WHERE code=?", (code,))
            self._conn.execute(
                "UPDATE stocks SET last_update=NULL, backfilled_1m=0 WHERE code=?",
                (code,),
            )
            self._conn.commit()
        self._factor_cache.pop(code, None)

    def delete_candles(self, code: str, k: str | None = None) -> None:
        with self._lock:
            if k:
                self._conn.execute("DELETE FROM candles WHERE code=? AND k=?", (code, k))
            else:
                self._conn.execute("DELETE FROM candles WHERE code=?", (code,))
            self._conn.commit()

    def _raw(self, code: str, k: str, start: int | None, end: int | None) -> list[dict]:
        sql = "SELECT ts, o, h, l, c, v, turnover_rate FROM candles WHERE code=? AND k=?"
        args: list = [code, k]
        if start is not None:
            sql += " AND ts>=?"
            args.append(int(start))
        if end is not None:
            sql += " AND ts<=?"
            args.append(int(end))
        sql += " ORDER BY ts"
        with self._lock:
            found = self._conn.execute(sql, args).fetchall()
        return [dict(row) for row in found]

    def raw_candles(self, code: str, k: str) -> list[dict]:
        return self._raw(code, k, None, None)

    def candles(self, code: str, k: str, start: int | None = None, end: int | None = None) -> list[dict]:
        if k in ("1m", "1d"):
            return self._adjust(code, self._raw(code, k, start, end))
        if k not in DERIVED:
            raise ValueError(f"unknown candle size {k}")
        base, rule = DERIVED[k]
        rows = self._adjust(code, self._raw(code, base, start, end))
        merged = resample(rows, rule)
        if start is not None:
            merged = [row for row in merged if row["ts"] >= start]
        if end is not None:
            merged = [row for row in merged if row["ts"] <= end]
        return merged

    def set_rehab(self, code: str, events: list[tuple[int, float, float]]) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM rehab WHERE code=?", (code,))
            self._conn.executemany(
                "INSERT OR REPLACE INTO rehab (code, ex_ts, a, b) VALUES (?,?,?,?)",
                [(code, int(ts), float(a), float(b)) for ts, a, b in events],
            )
            self._conn.execute("UPDATE stocks SET rehab_ts=? WHERE code=?", (int(time.time()), code))
            self._conn.commit()
        self._factor_cache.pop(code, None)

    def rehab(self, code: str) -> list[tuple[int, float, float]]:
        with self._lock:
            rows = self._conn.execute("SELECT ex_ts, a, b FROM rehab WHERE code=? ORDER BY ex_ts", (code,)).fetchall()
        return [(int(row["ex_ts"]), float(row["a"]), float(row["b"])) for row in rows]

    def set_price_mode(self, code: str, mode: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE stocks SET price_mode=? WHERE code=?", (mode, code))
            self._conn.execute("DELETE FROM fit_results WHERE code=?", (code,))
            self._conn.commit()
        self._factor_cache.pop(code, None)

    def _factors(self, code: str):
        """Futu's own adjustment is price*A + B per event, which goes negative far back.
        Each event becomes a ratio against the raw close before its ex-date instead,
        so adjusted prices stay positive and match Futu's near today."""
        with self._lock:
            mode = self._conn.execute("SELECT price_mode FROM stocks WHERE code=?", (code,)).fetchone()
            daily = self._conn.execute(
                "SELECT COUNT(*) AS n, MAX(ts) AS last FROM candles WHERE code=? AND k='1d'", (code,)
            ).fetchone()
        if not mode or mode["price_mode"] != "raw":
            return None
        events = self.rehab(code)
        if not events:
            return None
        key = (daily["n"], daily["last"], len(events), events[-1][0])
        cached = self._factor_cache.get(code)
        if cached and cached[0] == key:
            return cached[1]
        with self._lock:
            rows = self._conn.execute("SELECT ts, c FROM candles WHERE code=? AND k='1d' ORDER BY ts", (code,)).fetchall()
        ts = np.array([row["ts"] for row in rows], dtype=np.int64)
        closes = np.array([row["c"] if row["c"] is not None else np.nan for row in rows], dtype=float)
        ex = np.array([event[0] for event in events], dtype=np.int64)
        price_ratio = np.ones(len(events))
        volume_ratio = np.ones(len(events))
        for i, (ex_ts, a, b) in enumerate(events):
            j = int(np.searchsorted(ts, ex_ts, side="left")) - 1
            before = closes[j] if j >= 0 else np.nan
            ratio = (before * a + b) / before if np.isfinite(before) and before > 0 else a
            price_ratio[i] = ratio if np.isfinite(ratio) and ratio > 0 else a
            volume_ratio[i] = a if a > 0 else 1.0
        # suffix[i] = product of ratios of events i..end; bars before event i get it.
        price_suffix = np.append(np.cumprod(price_ratio[::-1])[::-1], 1.0)
        volume_suffix = np.append(np.cumprod(volume_ratio[::-1])[::-1], 1.0)
        value = (ex, price_suffix, volume_suffix)
        self._factor_cache[code] = (key, value)
        return value

    def _adjust(self, code: str, rows: list[dict]) -> list[dict]:
        if not rows:
            return rows
        factors = self._factors(code)
        if factors is None:
            return rows
        ex, price_suffix, volume_suffix = factors
        ts = np.fromiter((row["ts"] for row in rows), dtype=np.int64, count=len(rows))
        idx = np.searchsorted(ex, ts, side="right")
        pf = price_suffix[idx]
        vf = volume_suffix[idx]
        out = []
        for row, p, v in zip(rows, pf, vf):
            if p == 1.0 and v == 1.0:
                out.append(row)
                continue
            out.append({
                **row,
                "o": None if row["o"] is None else row["o"] * p,
                "h": None if row["h"] is None else row["h"] * p,
                "l": None if row["l"] is None else row["l"] * p,
                "c": None if row["c"] is None else row["c"] * p,
                "v": None if row["v"] is None else row["v"] / v,
            })
        return out

    def bounds(self, code: str, k: str) -> dict:
        base = DERIVED.get(k, (k, None))[0] if k not in ("1m", "1d") else k
        with self._lock:
            row = self._conn.execute(
                "SELECT MIN(ts) AS first, MAX(ts) AS last, COUNT(*) AS n FROM candles WHERE code=? AND k=?",
                (code, base),
            ).fetchone()
        return {"first": row["first"], "last": row["last"], "n": row["n"]}

    def upsert_stock(self, code: str, name: str | None = None, lot_size: int | None = None,
                     monitored: int | None = None) -> None:
        with self._lock:
            self._conn.execute("INSERT OR IGNORE INTO stocks (code, name) VALUES (?, ?)", (code, name or code))
            if name:
                self._conn.execute("UPDATE stocks SET name=? WHERE code=?", (name, code))
            if lot_size:
                self._conn.execute("UPDATE stocks SET lot_size=? WHERE code=?", (int(lot_size), code))
            if monitored is not None:
                self._conn.execute("UPDATE stocks SET monitored=? WHERE code=?", (1 if monitored else 0, code))
            self._conn.commit()

    def set_short(self, code: str, allow: bool | None = None, terms: tuple[bool, float] | None = None) -> None:
        """`allow` is the user's choice. `terms` is what the broker reported: (may be shorted, yearly fee)."""
        with self._lock:
            if allow is not None:
                self._conn.execute("UPDATE stocks SET allow_short=? WHERE code=?", (1 if allow else 0, code))
            if terms is not None:
                self._conn.execute(
                    "UPDATE stocks SET short_ok=?, short_fee_rate=? WHERE code=?",
                    (1 if terms[0] else 0, float(terms[1]), code),
                )
            self._conn.commit()

    def set_holdings(self, codes: set[str]) -> None:
        with self._lock:
            self._conn.execute("UPDATE stocks SET holding=0")
            for code in codes:
                self._conn.execute(
                    "INSERT INTO stocks (code, name, holding) VALUES (?, ?, 1) "
                    "ON CONFLICT(code) DO UPDATE SET holding=1",
                    (code, code),
                )
            self._conn.commit()

    def mark_updated(self, code: str, when: int | None = None) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE stocks SET last_update=? WHERE code=?",
                (int(when if when is not None else time.time()), code),
            )
            self._conn.commit()

    def set_backfilled(self, code: str, done: bool) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE stocks SET backfilled_1m=? WHERE code=?",
                (1 if done else 0, code),
            )
            self._conn.commit()

    def stocks(self, monitored_only: bool = False) -> list[dict]:
        sql = "SELECT * FROM stocks"
        if monitored_only:
            sql += " WHERE monitored=1"
        sql += " ORDER BY holding DESC, code"
        with self._lock:
            return [dict(row) for row in self._conn.execute(sql).fetchall()]

    def stock(self, code: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM stocks WHERE code=?", (code,)).fetchone()
        return dict(row) if row else None

    def save_fit(self, code: str, k: str, strategy: str, state: str, stats: dict,
                 sample: str, params: dict | None = None, pick_score: float | None = None) -> None:
        with self._lock:
            self._conn.execute(
                """INSERT INTO fit_results
                   (code, k, strategy, state, ret, win_rate, avg_win, avg_loss, max_dd,
                    n_trades, expectancy, too_few, sample, params, updated, pick_score)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(code, k, strategy, state) DO UPDATE SET
                     ret=excluded.ret, win_rate=excluded.win_rate, avg_win=excluded.avg_win,
                     avg_loss=excluded.avg_loss, max_dd=excluded.max_dd, n_trades=excluded.n_trades,
                     expectancy=excluded.expectancy, too_few=excluded.too_few, sample=excluded.sample,
                     params=excluded.params, updated=excluded.updated, pick_score=excluded.pick_score""",
                (
                    code, k, strategy, state, stats.get("ret"), stats.get("win_rate"),
                    stats.get("avg_win"), stats.get("avg_loss"), stats.get("max_dd"),
                    stats.get("n"), stats.get("expectancy"), 1 if stats.get("too_few") else 0,
                    sample, json.dumps(params or {}, ensure_ascii=False), int(time.time()), pick_score,
                ),
            )
            self._conn.commit()

    def fit(self, code: str, k: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM fit_results WHERE code=? AND k=? ORDER BY strategy, state",
                (code, k),
            ).fetchall()
        return [dict(row) for row in rows]

    def log_order(self, row: dict) -> int:
        with self._lock:
            cur = self._conn.execute(
                """INSERT INTO orders_log
                   (ts, code, side, qty, price, order_type, trd_env, acc_id, order_id, reason, status, source)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    int(row.get("ts") or time.time()), row.get("code"), row.get("side"),
                    row.get("qty"), row.get("price"), row.get("order_type"), row.get("trd_env"),
                    str(row.get("acc_id") or ""), row.get("order_id"), row.get("reason"),
                    row.get("status"), row.get("source"),
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def mark_order(self, row_id: int, status: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE orders_log SET status=? WHERE id=?", (status, row_id))
            self._conn.commit()

    def orders(self, limit: int = 200) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM orders_log ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [dict(row) for row in rows]

    def app_open_orders(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT * FROM orders_log
                   WHERE order_id IS NOT NULL AND order_id != ''
                     AND source IN ('manual', 'auto')
                     AND status NOT IN ('FILLED_ALL', 'CANCELLED_ALL', 'CANCEL_SENT', 'FAILED', 'DELETED')
                   ORDER BY id"""
            ).fetchall()
        return [dict(row) for row in rows]

    def save_rule(self, code: str, strategy: str, k: str, enabled: bool, trd_env: str, acc_id: str,
                  spec: dict | None = None, label: str | None = None) -> None:
        if trd_env not in ("SIMULATE", "REAL"):
            raise ValueError("trd_env must be SIMULATE or REAL")
        with self._lock:
            self._conn.execute(
                """INSERT INTO auto_rules (code, strategy, k, enabled, trd_env, acc_id, spec, label)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(code, strategy, k) DO UPDATE SET
                     enabled=excluded.enabled, trd_env=excluded.trd_env, acc_id=excluded.acc_id,
                     spec=excluded.spec, label=excluded.label""",
                (
                    code, strategy, k, 1 if enabled else 0, trd_env, str(acc_id or ""),
                    json.dumps(spec, ensure_ascii=False) if spec else None, label,
                ),
            )
            self._conn.commit()

    def add_anchor(self, row: dict) -> int:
        with self._lock:
            cur = self._conn.execute(
                """INSERT INTO anchors (code, k, spec, label, start_ts, start_price, created, source, note, active)
                   VALUES (?,?,?,?,?,?,?,?,?,1)""",
                (
                    row["code"], row["k"], json.dumps(row["spec"], ensure_ascii=False), row.get("label"),
                    int(row["start_ts"]), row.get("start_price"), int(time.time()),
                    row.get("source") or "manual", row.get("note") or "",
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def anchors(self, code: str | None = None, active_only: bool = True) -> list[dict]:
        sql = "SELECT * FROM anchors"
        args: list = []
        where = []
        if code:
            where.append("code=?")
            args.append(code)
        if active_only:
            where.append("active=1")
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id DESC"
        with self._lock:
            rows = [dict(row) for row in self._conn.execute(sql, args).fetchall()]
        for row in rows:
            row["spec"] = json.loads(row["spec"])
        return rows

    def anchor(self, anchor_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM anchors WHERE id=?", (int(anchor_id),)).fetchone()
        if not row:
            return None
        out = dict(row)
        out["spec"] = json.loads(out["spec"])
        return out

    def close_anchor(self, anchor_id: int) -> None:
        with self._lock:
            self._conn.execute("UPDATE anchors SET active=0 WHERE id=?", (int(anchor_id),))
            self._conn.commit()

    def rules(self) -> list[dict]:
        with self._lock:
            rows = [dict(row) for row in self._conn.execute(
                "SELECT * FROM auto_rules ORDER BY code, strategy"
            ).fetchall()]
        for row in rows:
            raw = row.get("spec")
            row["spec"] = json.loads(raw) if raw else None
        return rows

    def disable_all_rules(self) -> None:
        with self._lock:
            self._conn.execute("UPDATE auto_rules SET enabled=0")
            self._conn.commit()

    def set_rule_signal(self, code: str, strategy: str, k: str, ts: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE auto_rules SET last_signal_ts=? WHERE code=? AND strategy=? AND k=?",
                (int(ts), code, strategy, k),
            )
            self._conn.commit()

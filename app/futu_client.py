"""The only module that imports futu.

Connects to OpenD, reads quotes and accounts, and places orders.
Every order call passes trd_env explicitly. The library default is the real account.
"""

from __future__ import annotations

import signal
import socket
import threading
import time

import futu

# futu installs a SIGINT handler that exits the process. Leave Ctrl+C to the server.
if threading.current_thread() is threading.main_thread():
    signal.signal(signal.SIGINT, signal.SIG_DFL)

from .util import json_safe, parse_time_key


class FutuError(RuntimeError):
    pass


def probe(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _cell(value):
    if value is None:
        return None
    if hasattr(value, "item"):
        try:
            value = value.item()
        except Exception:
            return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
    if isinstance(value, (list, tuple)):
        return [_cell(item) for item in value]
    return value


def _frame(data) -> list[dict]:
    if data is None or not hasattr(data, "to_dict"):
        return []
    rows = []
    for record in data.to_dict(orient="records"):
        item = {}
        for key, value in record.items():
            parsed = _cell(value)
            if key in ("acc_id", "order_id") and parsed is not None:
                parsed = str(parsed)
            item[str(key)] = parsed
        rows.append(json_safe(item))
    return rows


def _kline_rows(data) -> list[dict]:
    rows = []
    for record in _frame(data):
        if not record.get("time_key"):
            continue
        rows.append({
            "code": record.get("code"),
            "ts": parse_time_key(record["time_key"]),
            "o": record.get("open"),
            "h": record.get("high"),
            "l": record.get("low"),
            "c": record.get("close"),
            "v": record.get("volume"),
            "turnover_rate": record.get("turnover_rate"),
        })
    return rows


class _KlinePush(futu.CurKlineHandlerBase):
    def __init__(self, holder: dict):
        super().__init__()
        self.holder = holder

    def on_recv_rsp(self, rsp_pb):
        ret, data = super().on_recv_rsp(rsp_pb)
        if ret == futu.RET_OK:
            callback = self.holder.get("fn")
            if callback:
                try:
                    callback(_kline_rows(data))
                except Exception:
                    pass
        return ret, data


class HistoryRequest:
    def __init__(self, client: "FutuClient", code: str, k: str, start: str, end: str | None):
        self.client = client
        self.code = code
        self.k = k
        self.start = start
        self.end = end
        self.page = None
        self.finished = False
        self.rows: list[dict] = []

    def fetch_page(self) -> list[dict]:
        if self.finished:
            return []
        rows, nxt = self.client.history_page(self.code, self.k, self.start, self.end, self.page)
        self.rows.extend(rows)
        if nxt and nxt == self.page:
            self.finished = True
            return rows
        self.page = nxt
        self.finished = not bool(nxt)
        return rows


class FutuClient:
    def __init__(self):
        self._lock = threading.RLock()
        self.quote = None
        self.trade = None
        self.connected = False
        self.error = ""
        self.trade_error = ""
        self._sub_code = None
        self._push = {"fn": None}
        self._handler = _KlinePush(self._push)

    def set_push(self, callback) -> None:
        self._push["fn"] = callback

    def close(self) -> None:
        with self._lock:
            self._close()

    def _close(self) -> None:
        for ctx in (self.quote, self.trade):
            if ctx is not None:
                try:
                    ctx.close()
                except Exception:
                    pass
        self.quote = None
        self.trade = None
        self.connected = False
        self._sub_code = None

    def connect(self, host: str, port: int, encrypt: bool = False, rsa_file: str = "") -> dict:
        with self._lock:
            self._close()
            self.error = ""
            self.trade_error = ""
            if not probe(host, port):
                self.error = f"连不上 {host}:{port}。请先打开并登录 OpenD。"
                return {"ok": False, "error": self.error}
            try:
                if encrypt:
                    if not rsa_file:
                        self.error = "加密连接需要密钥文件路径。"
                        return {"ok": False, "error": self.error}
                    futu.SysConfig.enable_proto_encrypt(True)
                    futu.SysConfig.set_init_rsa_file(rsa_file)
                else:
                    futu.SysConfig.enable_proto_encrypt(False)
                self.quote = futu.OpenQuoteContext(
                    host=host, port=int(port), is_encrypt=bool(encrypt), is_async_connect=False,
                )
                self.quote.set_handler(self._handler)
                self.connected = True
                try:
                    self.trade = futu.OpenSecTradeContext(
                        filter_trdmarket=futu.TrdMarket.NONE,
                        host=host,
                        port=int(port),
                        is_encrypt=bool(encrypt),
                        security_firm=futu.SecurityFirm.FUTUSECURITIES,
                    )
                except Exception as exc:
                    self.trade = None
                    self.trade_error = str(exc)
            except Exception as exc:
                self._close()
                self.error = str(exc)
                return {"ok": False, "error": self.error}
            return {"ok": True, "error": "", "trade_error": self.trade_error}

    def _need_quote(self):
        if self.quote is None:
            raise FutuError("还没有连接 OpenD")
        return self.quote

    def _need_trade(self):
        if self.trade is None:
            raise FutuError(self.trade_error or "交易连接没有建立")
        return self.trade

    def _env(self, trd_env: str):
        if trd_env == "SIMULATE":
            return futu.TrdEnv.SIMULATE
        if trd_env == "REAL":
            return futu.TrdEnv.REAL
        raise FutuError("必须写明 SIMULATE 或 REAL")

    def _check(self, ret, data):
        if ret != futu.RET_OK:
            raise FutuError(str(data))
        return data

    def accounts(self) -> list[dict]:
        with self._lock:
            ret, data = self._need_trade().get_acc_list()
            data = self._check(ret, data)
        return _frame(data)

    def _call_trade(self, fn, *args, **kwargs):
        with self._lock:
            ret, data = fn(*args, **kwargs)
            return self._check(ret, data)

    def funds(self, trd_env: str, acc_id: str, refresh: bool = False, currency: str = "HKD") -> dict:
        data = self._call_trade(
            self._need_trade().accinfo_query,
            trd_env=self._env(trd_env), acc_id=int(acc_id), refresh_cache=refresh,
            currency=futu.Currency.USD if currency == "USD" else futu.Currency.HKD,
        )
        rows = _frame(data)
        return rows[0] if rows else {}

    def short_terms(self, code: str) -> tuple[bool, float] | None:
        """Futu's own answer for one stock: may it be shorted, and the yearly borrow fee as a fraction.

        The library always asks the first real account. Reading it needs no unlock and places nothing.
        """
        with self._lock:
            ret, data = self._need_trade().get_margin_ratio([code])
            rows = _frame(self._check(ret, data))
        if not rows:
            return None
        # Futu gives short_fee_rate as a percent figure (4.5 means 4.5% a year).
        return bool(rows[0].get("is_short_permit")), float(rows[0].get("short_fee_rate") or 0) / 100

    def positions(self, trd_env: str, acc_id: str, refresh: bool = False) -> list[dict]:
        data = self._call_trade(
            self._need_trade().position_list_query,
            trd_env=self._env(trd_env), acc_id=int(acc_id), refresh_cache=refresh,
        )
        return _frame(data)

    def orders(self, trd_env: str, acc_id: str) -> list[dict]:
        data = self._call_trade(
            self._need_trade().order_list_query,
            trd_env=self._env(trd_env), acc_id=int(acc_id), refresh_cache=True,
        )
        return _frame(data)

    def history_orders(self, trd_env: str, acc_id: str) -> list[dict]:
        data = self._call_trade(
            self._need_trade().history_order_list_query,
            trd_env=self._env(trd_env), acc_id=int(acc_id),
        )
        return _frame(data)

    def unlock(self, password: str) -> None:
        with self._lock:
            ret, data = self._need_trade().unlock_trade(password=password, is_unlock=True)
            if ret != futu.RET_OK:
                text = str(data)
                if password and password in text:
                    text = "解锁失败"
                raise FutuError(text)

    def place_order(self, *, price, qty, code, side, order_type, trd_env, acc_id, remark="") -> dict:
        if trd_env not in ("SIMULATE", "REAL"):
            raise FutuError("下单必须写明 SIMULATE 或 REAL")
        side_enum = futu.TrdSide.BUY if str(side).upper() == "BUY" else futu.TrdSide.SELL
        type_enum = futu.OrderType.MARKET if str(order_type).upper() == "MARKET" else futu.OrderType.NORMAL
        note = (remark or "mv")[:20]
        with self._lock:
            ret, data = self._need_trade().place_order(
                price=float(price),
                qty=float(qty),
                code=code,
                trd_side=side_enum,
                order_type=type_enum,
                trd_env=self._env(trd_env),
                acc_id=int(acc_id),
                remark=note,
            )
            data = self._check(ret, data)
        rows = _frame(data)
        return rows[0] if rows else {"order_id": "", "order_status": "SUBMITTED"}

    def cancel_order(self, *, order_id, qty, price, trd_env, acc_id) -> None:
        with self._lock:
            ret, data = self._need_trade().modify_order(
                futu.ModifyOrderOp.CANCEL,
                str(order_id),
                float(qty),
                float(price),
                trd_env=self._env(trd_env),
                acc_id=int(acc_id),
            )
            self._check(ret, data)

    def watchlist(self) -> list[dict]:
        """User groups plus Futu's 全部 list.

        全部 already contains every market. Reading each system group (港股, 美股, …)
        hits Futu's limit of 10 calls per 30 seconds, and the rest come back empty.
        """
        with self._lock:
            ret, groups = self._need_quote().get_user_security_group(group_type=futu.UserSecurityGroupType.ALL)
            groups = self._check(ret, groups)
            frames = _frame(groups)
            wanted = [
                group for group in frames
                if group.get("group_name") == "全部" or group.get("group_type") == "CUSTOM"
            ] or frames
            output = []
            for group in wanted:
                name = group.get("group_name") or ""
                ret, stocks = self.quote.get_user_security(name)
                if ret != futu.RET_OK:
                    raise FutuError(str(stocks))
                output.append({
                    "group_name": name,
                    "group_type": group.get("group_type"),
                    "stocks": _frame(stocks),
                })
            return output

    def option_expiries(self, code: str) -> list[dict]:
        with self._lock:
            ret, data = self._need_quote().get_option_expiration_date(code)
            data = self._check(ret, data)
        return [
            {"date": str(row.get("strike_time") or ""), "days": int(row.get("option_expiry_date_distance") or 0)}
            for row in _frame(data)
            if row.get("strike_time")
        ]

    def option_chain(self, code: str, date: str) -> list[dict]:
        with self._lock:
            ret, data = self._need_quote().get_option_chain(code, start=date, end=date)
            data = self._check(ret, data)
        return _frame(data)

    def snapshots(self, codes: list[str]) -> list[dict]:
        if not codes:
            return []
        with self._lock:
            output = []
            quote = self._need_quote()
            for index in range(0, len(codes), 50):
                chunk = codes[index:index + 50]
                ret, data = quote.get_market_snapshot(chunk)
                output.extend(_frame(self._check(ret, data)))
            return output

    def market_states(self, codes: list[str]) -> list[dict]:
        if not codes:
            return []
        with self._lock:
            output = []
            quote = self._need_quote()
            for index in range(0, len(codes), 50):
                chunk = codes[index:index + 50]
                ret, data = quote.get_market_state(chunk)
                output.extend(_frame(self._check(ret, data)))
            return output

    def quota(self) -> dict:
        with self._lock:
            ret, data = self._need_quote().get_history_kl_quota(get_detail=False)
            data = self._check(ret, data)
        used, remain = data[0], data[1]
        return {"used": int(used), "remain": int(remain)}

    def open_history(self, code: str, k: str, start: str, end: str | None = None) -> HistoryRequest:
        if k not in ("1m", "1d"):
            raise FutuError("历史K线只下载 1 分钟和日线")
        return HistoryRequest(self, code, k, start, end)

    def history_page(self, code: str, k: str, start: str, end: str | None, page):
        ktype = futu.KLType.K_1M if k == "1m" else futu.KLType.K_DAY
        if not end:
            # Futu treats a missing end as start + 365 days, so a 1990 start would return nothing.
            end = time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400))
        with self._lock:
            ret, data, nxt = self._need_quote().request_history_kline(
                code,
                start=start,
                end=end,
                ktype=ktype,
                autype=futu.AuType.NONE,
                max_count=1000,
                page_req_key=page,
                extended_time=False,
            )
            if ret != futu.RET_OK:
                raise FutuError(str(data))
        return _kline_rows(data), nxt

    def rehab(self, code: str) -> list[tuple[int, float, float]]:
        """Split/dividend events as (ex-date ts, forward factor A, forward factor B)."""
        with self._lock:
            ret, data = self._need_quote().get_rehab(code)
            data = self._check(ret, data)
        events = []
        for row in _frame(data):
            a = row.get("forward_adj_factorA")
            b = row.get("forward_adj_factorB")
            a = 1.0 if a is None else float(a)
            b = 0.0 if b is None else float(b)
            if a == 1.0 and b == 0.0:
                continue
            events.append((parse_time_key(row["ex_div_date"]), a, b))
        return events

    def subscribe_1m(self, code: str) -> None:
        with self._lock:
            quote = self._need_quote()
            if self._sub_code and self._sub_code != code:
                quote.unsubscribe([self._sub_code], [futu.SubType.K_1M])
            if not code:
                self._sub_code = None
                return
            ret, data = quote.subscribe(
                [code], [futu.SubType.K_1M], is_first_push=True,
                subscribe_push=True, extended_time=False,
            )
            self._check(ret, data)
            self._sub_code = code

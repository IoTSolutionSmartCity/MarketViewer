"""Orders. The user only picks 模拟 / 真实 and 股票 / 期权; the account id is found
automatically from the order's market. Real trading needs an unlock every
session, and real automatic trading has its own second switch. Both start off.
The trade password is never stored.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from .backtest import lot_of, market_of, trade_cost
from .util import as_float
from .futu_client import FutuError
from .indicators import atr as atr_indicator
from .plans import SignalBook, validate
from .states import annotate
from .strategies import BY_ID

def account_cash(funds: dict) -> float:
    """Buying power. Futu often returns the string N/A for available_funds on a simulated account."""
    available = as_float(funds.get("available_funds"))
    if available is not None:
        return available
    power = as_float(funds.get("power"))
    if power is not None and power > 0:
        return power
    return as_float(funds.get("cash")) or 0.0


OPTION_CODE = re.compile(r"^[A-Z]{2}\.[A-Z0-9]+\d{6}[CP]\d+$")
AUTO_EVERY = 20.0
BAR_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "1d": 86400, "1w": 7 * 86400, "1mo": 31 * 86400}
MARKET_TZ = {"HK": "Asia/Hong_Kong", "US": "America/New_York"}
OPEN_SESSION = ("MORNING", "AFTERNOON")
ORDER_DONE = (
    "FILLED_ALL", "CANCELLED_ALL", "CANCELLED_PART", "SUBMIT_FAILED",
    "FAILED", "DISABLED", "DELETED", "FILL_CANCELLED",
)


def exchange_now(code: str) -> int | None:
    """Now on the exchange's clock, in the as-if-UTC seconds the candles use."""
    zone = MARKET_TZ.get(market_of(code))
    if not zone:
        return None
    return int(datetime.now(ZoneInfo(zone)).replace(tzinfo=timezone.utc).timestamp())


def is_option(code: str) -> bool:
    return bool(OPTION_CODE.match(str(code or "")))


USED_MARKETS = ("HK", "US")


def used_markets(account: dict) -> list[str]:
    return [market for market in (account.get("trdmarket_auth") or []) if market in USED_MARKETS]


def _sim_ok(account: dict, asset: str) -> bool:
    kind = str(account.get("sim_acc_type") or "")
    if kind in ("", "N/A", "STOCK_AND_OPTION"):
        return True
    return kind == asset


def pick_account(accounts: list[dict], env: str, asset: str, market: str) -> dict | None:
    pool = [row for row in accounts if row.get("trd_env") == env and used_markets(row)]
    if env == "SIMULATE":
        pool = [row for row in pool if _sim_ok(row, asset)]
    if market in ("HK", "US"):
        exact = [row for row in pool if market in (row.get("trdmarket_auth") or [])]
        if exact:
            pool = exact
    active = [row for row in pool if str(row.get("acc_status") or "ACTIVE") in ("ACTIVE", "N/A", "")]
    pool = active or pool
    return pool[0] if pool else None


class Trader:
    def __init__(self, client, store, config):
        self.client = client
        self.store = store
        self.config = config
        self.env = "SIMULATE"
        self.asset = "STOCK"
        self.real_auto_enabled = False
        self.unlocked = False
        self.killed = False
        self.loss_stopped = False
        self.accounts: list[dict] = []
        self.status = {"auto_note": "", "today_pl": None}
        self._stop = threading.Event()
        self._thread = None
        self._last_auto = 0.0
        self._day_start: dict[tuple, float] = {}
        self._sessions: dict | None = None

    @property
    def real_enabled(self) -> bool:
        return self.env == "REAL"

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="market-trader", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)

    def refresh_accounts(self) -> list[dict]:
        self.accounts = list(self.client.accounts())
        return self.accounts

    def resolve(self, env: str, code: str = "", asset: str | None = None) -> str:
        if not self.accounts:
            try:
                self.refresh_accounts()
            except FutuError:
                return ""
        kind = asset or ("OPTION" if is_option(code) else self.asset)
        market = market_of(code) if code else ""
        found = pick_account(self.accounts, env, kind, market)
        return str(found["acc_id"]) if found else ""

    def mode_accounts(self) -> list[dict]:
        """Hong Kong and US accounts only. Mainland accounts are not used."""
        rows = [row for row in self.accounts if row.get("trd_env") == self.env and used_markets(row)]
        rows.sort(key=lambda row: (0 if "HK" in used_markets(row) else 1, str(row.get("sim_acc_type") or "")))
        return rows

    def public_state(self) -> dict:
        return {
            "env": self.env,
            "asset": self.asset,
            "real_enabled": self.real_enabled,
            "real_auto_enabled": self.real_auto_enabled,
            "unlocked": self.unlocked,
            "killed": self.killed,
            "loss_stopped": self.loss_stopped,
            "accounts": [
                {
                    "acc_id": str(row.get("acc_id")),
                    "trd_env": row.get("trd_env"),
                    "markets": used_markets(row),
                    "sim_acc_type": row.get("sim_acc_type"),
                }
                for row in self.mode_accounts()
            ],
            "auto_note": self.status.get("auto_note") or "",
            "today_pl": self.status.get("today_pl"),
            "daily_loss_limit": self.config.data.get("daily_loss_limit") or 0,
        }

    def set_mode(self, env: str | None = None, asset: str | None = None) -> None:
        if env is not None:
            if env not in ("SIMULATE", "REAL"):
                raise PermissionError("账户只能是模拟或真实")
            if env == "REAL" and not self.unlocked:
                raise PermissionError("先输入交易密码解锁，才能切到真实账户")
            self.env = env
            if env == "SIMULATE":
                self.real_auto_enabled = False
        if asset is not None:
            if asset not in ("STOCK", "OPTION"):
                raise PermissionError("品种只能是股票或期权")
            self.asset = asset

    def unlock(self, password: str) -> None:
        if not password:
            raise PermissionError("请输入交易密码")
        try:
            self.client.unlock(password)
        except FutuError as exc:
            text = str(exc)
            if password in text:
                text = "解锁失败"
            raise PermissionError(text) from None
        self.unlocked = True

    def set_real_auto(self, enabled: bool) -> None:
        if enabled and (not self.unlocked or self.env != "REAL"):
            raise PermissionError("真实账户的自动交易要先解锁，并切到真实账户")
        self.real_auto_enabled = bool(enabled)

    def resume(self, kind: str) -> None:
        if kind == "kill":
            self.killed = False
            self.status["auto_note"] = "急停已解除。自动规则仍是关的，需要的话请重新打开。"
        elif kind == "loss":
            self.loss_stopped = False
            self.status["auto_note"] = "亏损停止已解除。自动规则仍是关的，需要的话请重新打开。"
        else:
            raise PermissionError("未知的恢复类型")

    def preview(self, *, code, side, qty, price, order_type, trd_env=None, acc_id=None) -> dict:
        env = trd_env or self.env
        self._check_order(side, qty, price, order_type, env, confirmed=True, source="preview")
        account = acc_id or self.resolve(env, code)
        cost = trade_cost(code, float(price), float(qty), side.upper(), self.config.data["costs"])
        return {
            "code": code,
            "side": side.upper(),
            "qty": float(qty),
            "price": float(price),
            "order_type": order_type.upper(),
            "trd_env": env,
            "asset": "OPTION" if is_option(code) else "STOCK",
            "acc_id": account,
            "estimated_cost": cost,
            "notional": float(price) * float(qty),
            "warning": "这是真实账户" if env == "REAL" else "这是模拟账户",
        }

    def place(self, *, code, side, qty, price, order_type, trd_env=None, acc_id=None,
              reason, confirmed, source="manual") -> dict:
        env = trd_env or self.env
        self._check_order(side, qty, price, order_type, env, confirmed=confirmed, source=source)
        if source == "auto" and self.killed:
            raise PermissionError("急停之后自动交易已关闭")
        if source == "auto" and self.loss_stopped:
            raise PermissionError("已触及当日亏损上限")
        if env == "REAL" and source == "auto" and not self.real_auto_enabled:
            raise PermissionError("真实账户自动交易开关是关的")
        account = str(acc_id or self.resolve(env, code))
        if not account:
            raise PermissionError("找不到这个市场的账户。请先在连接页连接 OpenD。")
        row = {
            "code": code, "side": side.upper(), "qty": float(qty), "price": float(price),
            "order_type": order_type.upper(), "trd_env": env, "acc_id": account,
            "reason": reason, "source": source,
        }
        try:
            result = self.client.place_order(
                price=float(price), qty=float(qty), code=code, side=side.upper(),
                order_type=order_type.upper(), trd_env=env, acc_id=account,
                remark=f"mv:{source}",
            )
        except Exception:
            self.store.log_order({**row, "order_id": "", "status": "FAILED"})
            raise
        self.store.log_order({
            **row,
            "order_id": str(result.get("order_id") or ""),
            "status": str(result.get("order_status") or "SUBMITTED"),
        })
        return result

    def _check_order(self, side, qty, price, order_type, trd_env, confirmed, source) -> None:
        if source != "preview" and not confirmed:
            raise PermissionError("下单需要确认")
        if trd_env not in ("SIMULATE", "REAL"):
            raise PermissionError("必须写明模拟盘或真实盘")
        if str(side).upper() not in ("BUY", "SELL"):
            raise PermissionError("方向只能是买入或卖出")
        if str(order_type).upper() not in ("NORMAL", "MARKET"):
            raise PermissionError("订单类型只能是限价或市价")
        if float(qty) <= 0 or float(price) <= 0:
            raise PermissionError("数量和价格要大于 0")
        if trd_env == "REAL" and (self.env != "REAL" or not self.unlocked):
            raise PermissionError("真实账户还锁着，或当前不在真实账户模式")

    def kill(self) -> dict:
        self.killed = True
        self.real_auto_enabled = False
        self.store.disable_all_rules()
        errors = []
        cancelled = 0
        for order in self.store.app_open_orders():
            try:
                self.client.cancel_order(
                    order_id=order.get("order_id"),
                    qty=order.get("qty") or 0,
                    price=order.get("price") or 0,
                    trd_env=order.get("trd_env"),
                    acc_id=order.get("acc_id"),
                )
                self.store.mark_order(order["id"], "CANCEL_SENT")
                cancelled += 1
            except Exception as exc:
                errors.append(str(exc))
        self.status["auto_note"] = "急停：自动交易已关闭，并尝试撤销本程序挂出的订单。"
        return {"cancelled": cancelled, "errors": errors}

    def _loop(self) -> None:
        while not self._stop.wait(1.0):
            if not self.client.connected or self.killed or self.loss_stopped:
                continue
            if time.time() - self._last_auto < AUTO_EVERY:
                continue
            self._last_auto = time.time()
            if not any(rule.get("enabled") for rule in self.store.rules()):
                continue
            try:
                if self._loss_hit():
                    continue
                self._auto_once()
            except Exception as exc:
                self.status["auto_note"] = str(exc)

    def _loss_hit(self) -> bool:
        limit = float(self.config.data.get("daily_loss_limit") or 0)
        if limit <= 0:
            return False
        worst = None
        seen = set()
        day = time.strftime("%Y-%m-%d")
        for rule in self.store.rules():
            if not rule.get("enabled"):
                continue
            account = rule.get("acc_id") or self.resolve(rule["trd_env"], rule["code"])
            key = (rule["trd_env"], str(account))
            if not account or key in seen:
                continue
            seen.add(key)
            try:
                positions = self.client.positions(rule["trd_env"], account)
                assets = float(self.client.funds(rule["trd_env"], account)["total_assets"])
            except (FutuError, KeyError, TypeError, ValueError) as exc:
                self.status["auto_note"] = f"读不到账户 {account} 的盈亏，这一轮不自动下单：{exc}"
                return True
            today = sum(float(pos["today_pl_val"]) for pos in positions if pos.get("today_pl_val") is not None)
            # Closed positions may drop out of today_pl_val, so also compare with the day's first asset value.
            change = min(today, assets - self._day_start.setdefault((*key, day), assets))
            worst = change if worst is None else min(worst, change)
        self.status["today_pl"] = worst
        if worst is not None and worst <= -abs(limit):
            self.loss_stopped = True
            self.store.disable_all_rules()
            self.status["auto_note"] = "有账户的当日亏损达到上限，自动交易已停止，直到你重新打开。"
            return True
        return False

    def _auto_once(self) -> None:
        self._sessions = None
        limit = float(self.config.data.get("daily_loss_limit") or 0)
        for rule in self.store.rules():
            if not rule.get("enabled"):
                continue
            if rule.get("trd_env") == "REAL" and (not self.real_auto_enabled or limit <= 0):
                continue
            try:
                self._rule(rule)
            except Exception as exc:
                self.status["auto_note"] = f"{rule.get('code')} {exc}"

    def _stale(self, code: str, k: str, last_bar_ts: int) -> str:
        slack = 2 * 60 * float(self.config.data.get("update_interval_minutes") or 15)
        if time.time() - ((self.store.stock(code) or {}).get("last_update") or 0) > slack:
            return "行情超过两个更新周期没有刷新"
        now = exchange_now(code)
        if now is None:
            return "这个市场不支持自动交易"
        if now - last_bar_ts > BAR_SECONDS.get(k, 86400) + slack:
            return "最新一根K线太旧"
        return ""

    def _in_session(self, code: str) -> bool:
        if self._sessions is None:
            codes = sorted({rule["code"] for rule in self.store.rules() if rule.get("enabled")})
            self._sessions = {row.get("code"): row.get("market_state") for row in self.client.market_states(codes)}
        return self._sessions.get(code) in OPEN_SESSION

    def _rule(self, rule: dict) -> None:
        spec = rule.get("spec") or ({"entry": rule["strategy"]} if rule["strategy"] in BY_ID else None)
        if not spec:
            return
        spec = validate(spec)
        code = rule["code"]
        k = rule.get("k") or "1d"
        rows = self.store.candles(code, k)
        if len(rows) < 60:
            return
        frame = pd.DataFrame(rows[-3000:]).reset_index(drop=True)
        simulate = rule.get("trd_env") != "REAL"
        if not simulate:
            stale = self._stale(code, k, int(frame["ts"].iloc[-1]))
            if stale:
                self.status["auto_note"] = f"{code} {stale}，这一轮不下单"
                return
        states = annotate(frame)["states"] if spec.get("regime") else None
        signal = SignalBook(frame, states).build(spec)
        if len(signal) < 2:
            return
        signal_ts = int(frame["ts"].iloc[-2])
        if rule.get("last_signal_ts") == signal_ts:
            return
        side_signal = int(signal[-2])
        if side_signal != 0 and not simulate and not self._in_session(code):
            self.status["auto_note"] = f"{code} 有信号，等开市后再下单"
            return
        self.store.set_rule_signal(code, rule["strategy"], k, signal_ts)
        if side_signal == 0:
            self.status["auto_note"] = f"{code} 上一根没有买卖信号，每 20 秒会再查一次"
            return
        # The backtest fills at the next open, so use the newest price, not the signal bar's close.
        price = float(frame["c"].iloc[-1])
        if price <= 0:
            return
        account = rule.get("acc_id") or self.resolve(rule["trd_env"], code)
        if not account:
            return
        for order in self.client.orders(rule["trd_env"], account):
            if order.get("code") == code and order.get("order_status") not in ORDER_DONE:
                self.status["auto_note"] = f"{code} 还有未成交的订单，这次信号不再下单"
                return
        held = self._held_qty(rule["trd_env"], account, code)
        if side_signal == 2:
            # Automatic orders never open a short. A short step only sells what is held.
            self.status["auto_note"] = f"{code} 这一步是卖空。自动下单不做空，只把持仓卖掉；要做空请自己下单"
            side_signal = -1
        if side_signal == 1 and held > 0:
            return
        if side_signal == -1 and held <= 0:
            return
        lot = lot_of(code, (self.store.stock(code) or {}).get("lot_size") or 0)
        if side_signal == 1:
            qty = self._buy_qty(frame, rule["trd_env"], account, code, price, lot)
            side = "BUY"
        else:
            qty = held
            side = "SELL"
        if qty <= 0:
            self.status["auto_note"] = f"{code} 购买力不够，这次没有下单，还会继续检查"
            return
        self.place(
            code=code, side=side, qty=qty, price=price, order_type="NORMAL",
            trd_env=rule["trd_env"], acc_id=account,
            reason=f"自动 {rule.get('label') or rule['strategy']} 上一根K线信号", confirmed=True, source="auto",
        )
        where = "模拟账户" if simulate else "真实账户"
        self.status["auto_note"] = f"{code} 已向{where}提交{('买入' if side == 'BUY' else '卖出')} {qty:g} 股"

    def enter_now(self, code: str, k: str, label: str) -> dict | None:
        """Open a simulated position at the last close so an anchor starts today."""
        rows = self.store.candles(code, k)
        if len(rows) < 20:
            raise PermissionError("K线太少，不能马上建仓")
        account = self.resolve("SIMULATE", code)
        if not account:
            raise PermissionError("找不到这个市场的模拟账户。请先连接 OpenD。")
        if self._held_qty("SIMULATE", account, code) > 0:
            return None
        frame = pd.DataFrame(rows[-300:]).reset_index(drop=True)
        price = float(frame["c"].iloc[-1])
        lot = lot_of(code, (self.store.stock(code) or {}).get("lot_size") or 0)
        qty = self._buy_qty(frame, "SIMULATE", account, code, price, lot)
        if qty <= 0:
            raise PermissionError("模拟账户购买力不足，买不了一手。如果现金已经是负的，先在富途减掉一部分模拟持仓。")
        return self.place(
            code=code, side="BUY", qty=qty, price=price, order_type="NORMAL",
            trd_env="SIMULATE", acc_id=account,
            reason=f"锚点 {label} 从现在开始", confirmed=True, source="anchor",
        )

    def _held_qty(self, trd_env: str, acc_id: str, code: str) -> float:
        for pos in self.client.positions(trd_env, acc_id):
            if pos.get("code") == code:
                try:
                    return float(pos.get("can_sell_qty") or pos.get("qty") or 0)
                except (TypeError, ValueError):
                    return 0.0
        return 0.0

    def _buy_qty(self, frame: pd.DataFrame, trd_env: str, acc_id: str, code: str, price: float, lot: int = 1) -> int:
        """Risk 1% of cash per trade, rounded to whole lots, at least one lot if affordable."""
        try:
            # Cash must be in the stock's currency, or US sizes come out about 7.8 times too big.
            funds = self.client.funds(trd_env, acc_id, currency="USD" if market_of(code) == "US" else "HKD")
            cash = account_cash(funds)
        except FutuError:
            return 0
        if cash <= 0 or price <= 0:
            return 0
        series = atr_indicator(frame["h"].astype(float), frame["l"].astype(float), frame["c"].astype(float), 14)
        raw = series.iloc[-2]
        distance = 2 * float(raw) if pd.notna(raw) and float(raw) > 0 else price * 0.05
        lot = max(int(lot or 1), 1)
        qty = max(int((cash * 0.01) / distance) if distance > 0 else 0, lot)
        qty = min(qty, int(cash / price))
        return (qty // lot) * lot

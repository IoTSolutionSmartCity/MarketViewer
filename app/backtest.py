"""Backtests that fill at the next candle's open and subtract costs.

Parameters are chosen on the earlier 70% of the bars and judged on the later
30%. A result with fewer than 30 trades is marked too small to trust.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .indicators import atr as atr_indicator
from .strategies import Strategy

DISCLAIMER = "这是这段历史里的结果，不是对以后的预测。"
MIN_TRADES = 30


def market_of(code: str) -> str:
    if str(code).startswith("HK."):
        return "HK"
    if str(code).startswith("US."):
        return "US"
    return "OTHER"


def lot_of(code: str, lot_size: int = 0) -> int:
    if lot_size and int(lot_size) > 0:
        return int(lot_size)
    return 100 if market_of(code) == "HK" else 1


def trade_cost(code: str, price: float, qty: float, side: str, costs: dict) -> float:
    notional = abs(float(price) * float(qty))
    market = market_of(code)
    if market == "HK":
        commission = max(notional * float(costs["hk_commission_rate"]), float(costs["hk_min_commission"]))
        stamp = notional * float(costs["hk_stamp_rate"])
        slip = notional * float(costs["hk_slippage_bps"]) / 10000.0
        return commission + stamp + float(costs["hk_platform"]) + slip
    if market == "US":
        commission = max(float(qty) * float(costs["us_per_share"]), float(costs["us_min"]))
        platform = float(qty) * float(costs["us_platform_per_share"])
        slip = notional * float(costs["us_slippage_bps"]) / 10000.0
        return commission + platform + slip
    slip = notional * float(costs["other_slippage_bps"]) / 10000.0
    return notional * float(costs["other_rate"]) + slip


def _drawdown(equity) -> float:
    values = np.asarray(equity, dtype=float)
    if values.size == 0:
        return 0.0
    peak = np.maximum.accumulate(values)
    with np.errstate(divide="ignore", invalid="ignore"):
        drop = np.where(peak > 0, (peak - values) / peak, 0.0)
    return float(np.nanmax(drop)) if drop.size else 0.0


def stats_from_trades(trades: list[dict], equity: list[float], start_equity: float) -> dict:
    pnls = [float(trade["pnl_pct"]) for trade in trades]
    wins = [value for value in pnls if value > 0]
    losses = [abs(value) for value in pnls if value <= 0]
    n = len(trades)
    end = float(equity[-1]) if len(equity) else start_equity
    expectancy = (sum(pnls) / n) if n else None
    avg_loss = (sum(losses) / len(losses)) if losses else 0.0
    avg_win = (sum(wins) / len(wins)) if wins else 0.0
    return {
        "n": n,
        "win_rate": (len(wins) / n) if n else None,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "payoff": (avg_win / avg_loss) if avg_loss else None,
        "max_dd": _drawdown(equity),
        "expectancy": expectancy,
        "ret": (end / start_equity - 1) if start_equity else None,
        "too_few": n < MIN_TRADES,
        "end_equity": end,
    }


def _subset_stats(trades: list[dict]) -> dict:
    equity = [1.0]
    for trade in trades:
        equity.append(equity[-1] * (1 + float(trade["pnl_pct"])))
    return stats_from_trades(trades, equity, 1.0)


def _atr(df: pd.DataFrame) -> pd.Series:
    return atr_indicator(df["h"].astype(float), df["l"].astype(float), df["c"].astype(float), 14)


def run_backtest(df: pd.DataFrame, signal: pd.Series, code: str, costs: dict,
                 states: list[str] | None = None, cash: float = 100_000,
                 start: int = 0, end: int | None = None, lot_size: int = 0,
                 atr: pd.Series | None = None, keep_curve: bool = True, full: bool = False,
                 short: bool = False) -> dict:
    """Execute signal[i] at the open of bar i+1. `start`/`end` bound the signal index.

    A 1 goes long, a 2 goes short and a -1 closes whatever is open. A position
    is long or short, never both: the opposite order closes it first. With
    `short`, a 1 is read as a 2. Shorts pay a yearly borrow fee for the days held.
    shortcut: no margin call or forced buy-back is modelled, add one before shorts leave the simulator.

    Only bars with a signal are visited in Python; the equity curve is filled in
    with numpy, so hundreds of runs over thousands of bars stay fast.
    Sizing risks 1% per trade; `full` puts all cash in so returns compare with buy-and-hold.
    """
    frame = df.reset_index(drop=True)
    n = len(frame)
    sig = np.asarray(signal, dtype=float)
    sig = np.nan_to_num(sig, nan=0.0).astype(int)
    if len(sig) != n:
        raise ValueError("signal length does not match candles")
    stop_at = n if end is None else min(int(end), n)
    if states is None:
        states = ["neutral"] * n
    opens = frame["o"].to_numpy(dtype=float)
    closes = frame["c"].to_numpy(dtype=float)
    times = frame["ts"].to_numpy(dtype=np.int64)
    atr_values = None if atr is None else np.asarray(atr, dtype=float)
    equity_cash = float(cash)
    shares = 0
    entry_price = 0.0
    entry_cost = 0.0
    entry_i = None
    trades = []
    events = []
    lot = lot_of(code, lot_size)
    borrow_rate = float(costs.get("short_borrow_rate", 0.03))
    for signal_i in np.flatnonzero(sig):
        signal_i = int(signal_i)
        if signal_i < start or signal_i >= stop_at or signal_i + 1 >= n:
            continue
        i = signal_i + 1
        side = sig[signal_i]
        price = float(opens[i])
        if not np.isfinite(price) or price <= 0:
            continue
        if side not in (1, 2, -1):
            continue
        want = 0 if side == -1 else -1 if (side == 2 or short) else 1
        have = (shares > 0) - (shares < 0)
        if have and want != have:
            qty = abs(shares)
            base = entry_price * qty
            days = (int(times[i]) - int(times[entry_i + 1])) / 86400
            cost = trade_cost(code, price, qty, "SELL" if have > 0 else "BUY", costs)
            if have < 0:
                cost += borrow_rate * base * days / 365
            equity_cash += have * price * qty - cost
            pnl = have * (price - entry_price) * qty - cost - entry_cost
            trades.append({
                "entry_index": entry_i,
                "exit_index": signal_i,
                "entry_ts": int(times[entry_i + 1]),
                "exit_ts": int(times[i]),
                "entry": entry_price,
                "exit": price,
                "qty": qty,
                "side": "short" if have < 0 else "long",
                "pnl": pnl,
                "pnl_pct": (pnl / base) if base else 0.0,
                "state": states[entry_i] if entry_i is not None else "neutral",
            })
            shares = 0
            events.append((i, equity_cash, 0))
        if want and shares == 0:
            distance = price * 0.05
            if atr_values is not None and signal_i < len(atr_values):
                raw = atr_values[signal_i]
                if np.isfinite(raw) and raw > 0:
                    distance = 2 * float(raw)
            if full:
                qty = int(equity_cash / (price * 1.003))
            else:
                qty = int((equity_cash * 0.01) / distance) if distance > 0 else 0
                # One lot at least, or expensive HK stocks with 100-share lots would never trade.
                qty = max(qty, lot)
            if lot > 1:
                qty = (qty // lot) * lot
            while qty > 0:
                cost = trade_cost(code, price, qty, "BUY" if want > 0 else "SELL", costs)
                if price * qty + cost <= equity_cash:
                    equity_cash -= want * price * qty + cost
                    shares = want * qty
                    entry_price = price
                    entry_cost = cost
                    entry_i = signal_i
                    events.append((i, equity_cash, shares))
                    break
                qty -= lot
    cash_line = np.full(n, float(cash))
    share_line = np.zeros(n)
    for index, (bar, cash_after, shares_after) in enumerate(events):
        stop = events[index + 1][0] if index + 1 < len(events) else n
        cash_line[bar:stop] = cash_after
        share_line[bar:stop] = shares_after
    equity = cash_line + share_line * np.nan_to_num(closes, nan=0.0)
    open_trade = None
    if shares != 0 and entry_i is not None:
        last = float(closes[-1])
        open_trade = {
            "entry_ts": int(times[entry_i + 1]),
            "entry": entry_price,
            "qty": abs(shares),
            "side": "short" if shares < 0 else "long",
            "mark": last,
            "pnl_pct": (1 if shares > 0 else -1) * (last - entry_price) / entry_price if entry_price else 0.0,
        }
    curve = []
    if keep_curve:
        curve = [{"time": int(times[i]), "value": float(equity[i])} for i in range(start, n)]
    window = equity[start:] if start < n else equity
    return {
        "trades": trades,
        "equity": curve,
        "open": open_trade,
        "stats": stats_from_trades(trades, window, cash),
    }


def _markers(frame: pd.DataFrame, signal: pd.Series) -> list[dict]:
    marks = []
    values = np.nan_to_num(np.asarray(signal, dtype=float), nan=0.0).astype(int)
    for index in np.flatnonzero(values):
        index = int(index)
        side = int(values[index])
        marks.append({
            "time": int(frame["ts"].iloc[index]),
            "side": "buy" if side == 1 else "sell",
        })
    return marks


def _score(result: dict) -> float:
    stats = result["stats"]
    if not stats["n"] or stats["n"] < 5 or stats["expectancy"] is None:
        return -1e18
    return float(stats["expectancy"])


def _by_state(result: dict) -> dict:
    out = {"ALL": result["stats"]}
    grouped: dict[str, list] = {}
    for trade in result["trades"]:
        grouped.setdefault(trade["state"], []).append(trade)
    for name, items in grouped.items():
        out[name] = _subset_stats(items)
    return out


def evaluate(df: pd.DataFrame, strategy: Strategy, code: str, costs: dict,
             states: list[str], lot_size: int = 0, cash: float = 100_000,
             keep_curves: bool = False) -> dict:
    frame = df.reset_index(drop=True)
    n = len(frame)
    split = int(n * 0.7)
    short = split < 80 or (n - split) < 30
    if short:
        params = dict(strategy.defaults)
        signal = strategy.signal(frame, params)
        full = run_backtest(
            frame, signal, code, costs, states, cash, lot_size=lot_size,
            atr=_atr(frame), keep_curve=keep_curves,
        )
        by_state = _by_state(full)
        return {
            "rank": {name: stats["expectancy"] for name, stats in by_state.items()},
            "id": strategy.id,
            "name": strategy.name,
            "params": params,
            "sample": "full",
            "insample": None,
            "oos": None,
            "judged": full,
            "by_state": by_state,
            "markers": _markers(frame, signal),
        }

    best = dict(strategy.grid[0] if strategy.grid else strategy.defaults)
    best_score = -1e18
    train = frame.iloc[:split].reset_index(drop=True)
    train_states = states[:split]
    for params in strategy.grid or [strategy.defaults]:
        trial = run_backtest(
            train, strategy.signal(train, params), code, costs, train_states, cash,
            lot_size=lot_size, atr=_atr(train), keep_curve=False,
        )
        score = _score(trial)
        if score > best_score:
            best_score = score
            best = dict(params)

    insample = run_backtest(
        train, strategy.signal(train, best), code, costs, train_states, cash,
        lot_size=lot_size, atr=_atr(train), keep_curve=False,
    )
    full_signal = strategy.signal(frame, best)
    oos = run_backtest(
        frame, full_signal, code, costs, states, cash, start=split,
        lot_size=lot_size, atr=_atr(frame), keep_curve=keep_curves,
    )
    by_state = _by_state(oos)
    return {
        # Ranked on the earlier bars only, so the later bars stay an honest check.
        "rank": {
            name: stats["expectancy"] for name, stats in _by_state(insample).items()
            if name == "ALL" or stats["n"] >= 5
        },
        "id": strategy.id,
        "name": strategy.name,
        "params": best,
        "sample": "oos",
        "insample": insample,
        "oos": oos,
        "judged": oos,
        "by_state": by_state,
        "markers": _markers(frame, full_signal),
    }

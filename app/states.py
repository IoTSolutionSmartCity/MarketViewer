"""Market state and turning points for every candle.

States use the starting rules in PLAN.md. A turning point is a state change,
a 1-2-3 reversal, a MACD or RSI divergence, or a break of the last swing.
Swings are only used after two later candles have confirmed them, so a mark
never depends on prices that were not yet known.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .indicators import compute

STATE_NAME = {
    "up": "上涨趋势",
    "down": "下跌趋势",
    "range": "震荡",
    "squeeze": "收口",
    "neutral": "不明",
}


def _finite(value) -> bool:
    try:
        return bool(np.isfinite(value))
    except TypeError:
        return False


def _squeeze(width: pd.Series, window: int = 126) -> np.ndarray:
    values = width.to_numpy(dtype=float)
    out = np.zeros(len(values), dtype=bool)
    if len(values) < 20:
        return out
    span = min(window, len(values))
    for i in range(19, len(values)):
        start = max(0, i + 1 - span)
        chunk = values[start:i + 1]
        chunk = chunk[np.isfinite(chunk)]
        if len(chunk) < 20 or not np.isfinite(values[i]):
            continue
        out[i] = float(np.mean(chunk <= values[i])) <= 0.20
    return out


def _confirmed_swings(high: np.ndarray, low: np.ndarray):
    """Item i is the swing confirmed by bar i, or None. The swing itself is at i-2."""
    found = [None] * len(high)
    for i in range(len(high)):
        j = i - 2
        if j < 2 or i >= len(high):
            continue
        segment_h = high[j - 2:j + 3]
        segment_l = low[j - 2:j + 3]
        is_high = high[j] == np.max(segment_h) and high[j] > high[j - 1] and high[j] > high[j + 1]
        is_low = low[j] == np.min(segment_l) and low[j] < low[j - 1] and low[j] < low[j + 1]
        if is_high and not is_low:
            found[i] = ("H", j, float(high[j]))
        elif is_low and not is_high:
            found[i] = ("L", j, float(low[j]))
    return found


def annotate(df: pd.DataFrame, ind: dict | None = None) -> dict:
    if df.empty:
        return {"states": [], "turns": []}
    if ind is None:
        ind = compute(df)
    close = df["c"].astype(float)
    high = df["h"].astype(float)
    low = df["l"].astype(float)
    adx = ind["adx"]
    sma20 = ind["sma20"]
    sma60 = ind["sma60"]
    hh = high.rolling(20).max()
    ll = low.rolling(20).min()
    higher = (hh > hh.shift(20)) & (ll > ll.shift(20))
    lower = (hh < hh.shift(20)) & (ll < ll.shift(20))
    up = (adx > 25) & (close > sma20) & (close > sma60) & higher
    down = (adx > 25) & (close < sma20) & (close < sma60) & lower
    squeeze = _squeeze(ind["boll_width"])
    labels = np.array(["neutral"] * len(df), dtype=object)
    adx_values = adx.to_numpy(dtype=float)
    labels[np.isfinite(adx_values) & (adx_values < 20)] = "range"
    labels[squeeze] = "squeeze"
    labels[up.fillna(False).to_numpy()] = "up"
    labels[down.fillna(False).to_numpy()] = "down"

    high_v = high.to_numpy(dtype=float)
    low_v = low.to_numpy(dtype=float)
    close_v = close.to_numpy(dtype=float)
    dif = ind["dif"].to_numpy(dtype=float)
    rsi = ind["rsi14"].to_numpy(dtype=float)
    atr = ind["atr14"].to_numpy(dtype=float)
    confirmed = _confirmed_swings(high_v, low_v)
    turns = []
    swings = []
    armed = None
    last_low = None
    last_high = None

    def add(index: int, kind: str, text: str) -> None:
        if index < 30:
            return
        turns.append({
            "index": index,
            "ts": int(df["ts"].iloc[index]),
            "kind": kind,
            "text": text,
        })

    for i in range(len(df)):
        if i > 0 and labels[i] != labels[i - 1]:
            add(i, "state", f"状态从{STATE_NAME[labels[i - 1]]}变为{STATE_NAME[labels[i]]}")
        swing = confirmed[i]
        if swing:
            swings.append(swing)
            if swing[0] == "H":
                last_high = swing[2]
            else:
                last_low = swing[2]
            if len(swings) >= 3:
                first, mid, last = swings[-3], swings[-2], swings[-1]
                if first[0] == "H" and mid[0] == "L" and last[0] == "H" and last[2] < first[2]:
                    armed = ("down", mid[2], i)
                if first[0] == "L" and mid[0] == "H" and last[0] == "L" and last[2] > first[2]:
                    armed = ("up", mid[2], i)
            for prev in reversed(swings[:-1]):
                if prev[0] != swing[0] or swing[1] - prev[1] < 5:
                    continue
                if not _finite(atr[swing[1]]):
                    break
                if swing[0] == "H" and swing[2] >= prev[2] + atr[swing[1]]:
                    if _finite(dif[swing[1]]) and _finite(dif[prev[1]]) and dif[swing[1]] < dif[prev[1]]:
                        add(i, "macd_div", "MACD 顶背离：价格创新高，DIF 没有")
                    if _finite(rsi[swing[1]]) and _finite(rsi[prev[1]]) and rsi[swing[1]] < rsi[prev[1]]:
                        add(i, "rsi_div", "RSI 顶背离：价格创新高，RSI 没有")
                if swing[0] == "L" and swing[2] <= prev[2] - atr[swing[1]]:
                    if _finite(dif[swing[1]]) and _finite(dif[prev[1]]) and dif[swing[1]] > dif[prev[1]]:
                        add(i, "macd_div", "MACD 底背离：价格创新低，DIF 没有")
                    if _finite(rsi[swing[1]]) and _finite(rsi[prev[1]]) and rsi[swing[1]] > rsi[prev[1]]:
                        add(i, "rsi_div", "RSI 底背离：价格创新低，RSI 没有")
                break
        if armed and i > armed[2]:
            if armed[0] == "down" and close_v[i] < armed[1]:
                add(i, "one_two_three", "1-2-3 转跌：反抽没创新高，并跌破中间的低点")
                armed = None
            elif armed[0] == "up" and close_v[i] > armed[1]:
                add(i, "one_two_three", "1-2-3 转涨：回踩没创新低，并升破中间的高点")
                armed = None
        if last_low is not None and i > 0 and close_v[i - 1] >= last_low > close_v[i]:
            add(i, "swing_break", "跌破前一个摆动低点")
        if last_high is not None and i > 0 and close_v[i - 1] <= last_high < close_v[i]:
            add(i, "swing_break", "升破前一个摆动高点")
    return {"states": labels.tolist(), "turns": turns}

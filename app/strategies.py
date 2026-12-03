"""Nine long-only strategies from PLAN.md. Each signal is -1, 0 or 1.

A 1 is an entry. A -1 is an exit. The backtest fills the order at the next
candle's open, so these functions only look at the current candle and earlier.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .indicators import adx as adx_fn
from .indicators import boll, donchian, ema, kdj, macd, obv, rsi, sma, volume_ratio


def _edges(index, buy: pd.Series, sell: pd.Series) -> pd.Series:
    signal = pd.Series(0, index=index, dtype=int)
    buy = buy.fillna(False)
    sell = sell.fillna(False)
    signal.loc[buy & ~sell] = 1
    signal.loc[sell] = -1
    return signal


def _cross_up(fast: pd.Series, slow: pd.Series) -> pd.Series:
    return (fast > slow) & (fast.shift(1) <= slow.shift(1))


def _cross_down(fast: pd.Series, slow: pd.Series) -> pd.Series:
    return (fast < slow) & (fast.shift(1) >= slow.shift(1))


class Strategy:
    def __init__(self, sid, name, group, summary, fails, defaults, grid, build, solo: bool = False):
        self.id = sid
        self.name = name
        self.group = group
        self.summary = summary
        self.fails = fails
        self.defaults = defaults
        self.grid = grid
        self._build = build
        self.solo = solo

    def signal(self, df: pd.DataFrame, params: dict | None = None) -> pd.Series:
        if df.empty:
            return pd.Series(dtype=int)
        return self._build(df, {**self.defaults, **(params or {})})

    def public(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "group": self.group,
            "summary": self.summary,
            "fails": self.fails,
            "defaults": self.defaults,
        }


def _ma(df, p):
    close = df["c"].astype(float)
    fast = sma(close, int(p["fast"]))
    slow = sma(close, int(p["slow"]))
    return _edges(df.index, _cross_up(fast, slow), _cross_down(fast, slow))


def _macd_zero(df, p):
    dif, _dea, _hist = macd(df["c"].astype(float), int(p["fast"]), int(p["slow"]), int(p["signal"]))
    zero = pd.Series(0.0, index=df.index)
    return _edges(df.index, _cross_up(dif, zero), _cross_down(dif, zero))


def _turtle(df, p):
    upper, lower = donchian(df["h"].astype(float), df["l"].astype(float), int(p["entry"]), int(p["exit"]))
    close = df["c"].astype(float)
    buy = (close > upper) & (close.shift(1) <= upper.shift(1))
    sell = (close < lower) & (close.shift(1) >= lower.shift(1))
    return _edges(df.index, buy, sell)


def _adx_trend(df, p):
    close = df["c"].astype(float)
    fast = sma(close, int(p["fast"]))
    slow = sma(close, int(p["slow"]))
    _plus, _minus, adx_line = adx_fn(df["h"].astype(float), df["l"].astype(float), close, int(p["adx_n"]))
    buy = _cross_up(fast, slow) & (adx_line > float(p["adx_min"]))
    sell = _cross_down(fast, slow)
    return _edges(df.index, buy, sell)


def _boll_revert(df, p):
    close = df["c"].astype(float)
    mid, _up, low, _b, _w = boll(close, int(p["n"]), float(p["mult"]))
    buy = (close < low) & (close.shift(1) >= low.shift(1))
    sell = (close >= mid) & (close.shift(1) < mid.shift(1))
    return _edges(df.index, buy, sell)


def _rsi_revert(df, p):
    line = rsi(df["c"].astype(float), int(p["n"]))
    low = float(p["low"])
    high = float(p["high"])
    buy = (line < low) & (line.shift(1) >= low)
    sell = (line > high) & (line.shift(1) <= high)
    return _edges(df.index, buy, sell)


def _kdj_volume(df, p):
    k, d, _j = kdj(df["h"].astype(float), df["l"].astype(float), df["c"].astype(float), int(p["n"]))
    vol_ok = volume_ratio(df["v"].astype(float)) > 1
    buy = _cross_up(k, d) & (k < float(p["low"])) & vol_ok
    sell = _cross_down(k, d) & (k > float(p["high"]))
    return _edges(df.index, buy, sell)


def _squeeze(df, p):
    close = df["c"].astype(float)
    mid, up, _low, _b, width = boll(close, int(p["n"]), float(p["mult"]))
    window = int(p["window"])
    rank = []
    values = width.to_numpy(dtype=float)
    for i in range(len(values)):
        start = max(0, i + 1 - window)
        chunk = values[start:i + 1]
        chunk = chunk[np.isfinite(chunk)]
        if len(chunk) < 20 or not np.isfinite(values[i]):
            rank.append(False)
        else:
            rank.append(float(np.mean(chunk <= values[i])) <= float(p["pct"]))
    squeezed = pd.Series(rank, index=df.index)
    recent = squeezed.rolling(int(p["lookback"])).max().shift(1).fillna(0).astype(bool)
    buy = recent & (close > up) & (close.shift(1) <= up.shift(1))
    sell = (close < mid) & (close.shift(1) >= mid.shift(1))
    return _edges(df.index, buy, sell)


PULLBACK_DEFAULTS = {
    "fast": 9, "mid": 21, "slow": 50, "breakout": 20, "lookback": 15, "rise": 5,
    "touch": 0.003, "extend": 0.08, "adr_n": 20, "adr_min": 0.035,
}


def pullback_series(df: pd.DataFrame, params: dict | None = None) -> dict:
    """Daily version of a tight-stop momentum pullback.

    Buy the first bar that closes back above a rising 9 EMA after a 20-bar
    high, while 9 > 21 > 50 and the average daily range is wide. Sell the
    first close back under the 9 EMA. The breakout bar itself is never a buy.
    """
    p = {**PULLBACK_DEFAULTS, **(params or {})}
    close = df["c"].astype(float)
    high = df["h"].astype(float)
    low = df["l"].astype(float)
    e9 = ema(close, int(p["fast"]))
    e21 = ema(close, int(p["mid"]))
    e50 = ema(close, int(p["slow"]))
    adr = ((high - low) / close.replace(0, np.nan)).rolling(int(p["adr_n"])).mean()
    prior_high = high.shift(1).rolling(int(p["breakout"])).max()
    broke = ((close > prior_high) & (close.shift(1) <= prior_high.shift(1))).fillna(False)
    recent = broke.rolling(int(p["lookback"])).max().shift(1).fillna(0).astype(bool)
    rise = int(p["rise"])
    stack = ((e9 > e21) & (e21 > e50)).fillna(False)
    rising = ((e9 > e9.shift(rise)) & (e21 > e21.shift(rise)) & (e50 > e50.shift(rise))).fillna(False)
    above = (close > e21).fillna(False)
    touch = (low <= e9 * (1 + float(p["touch"]))).fillna(False)
    reclaim = (close > e9).fillna(False)
    not_ext = ((close / e9.replace(0, np.nan) - 1) <= float(p["extend"])).fillna(False)
    liquid = (adr >= float(p["adr_min"])).fillna(False)
    raw = (stack & rising & above & recent & touch & reclaim & not_ext & liquid).to_numpy(dtype=bool)
    buy = np.zeros(len(df), dtype=bool)
    seen = False
    used = False
    for i, is_break in enumerate(broke.to_numpy(dtype=bool)):
        if is_break:
            seen = True
            used = False
            continue
        if seen and not used and raw[i]:
            buy[i] = True
            used = True
    sell = ((close < e9) & (close.shift(1) >= e9.shift(1))).fillna(False)
    return {
        "e9": e9, "e21": e21, "e50": e50, "adr": adr, "broke": broke,
        "buy": pd.Series(buy, index=df.index), "sell": sell,
        "stack": stack, "rising": rising, "above": above, "recent": recent,
        "touch": touch, "reclaim": reclaim, "not_ext": not_ext, "liquid": liquid,
    }


def pullback_read(df: pd.DataFrame) -> dict:
    """Which of the pullback conditions the latest bar passes."""
    series = pullback_series(df)
    i = len(df) - 1
    labels = [
        ("stack", "9 EMA > 21 EMA > 50 EMA"),
        ("rising", "三条均线都比 5 根前高"),
        ("above", "收盘在 21 EMA 上方"),
        ("recent", "最近 15 根里先突破过 20 根高点"),
        ("touch", "这根最低价碰到 9 EMA"),
        ("reclaim", "收盘站回 9 EMA 上方"),
        ("not_ext", "收盘离 9 EMA 不超过 8%"),
        ("liquid", "20 日平均波幅至少 3.5%"),
    ]
    checks = [{"id": key, "ok": bool(series[key].iloc[i]), "text": text} for key, text in labels]
    buy_today = bool(series["buy"].iloc[i])
    signal = _edges(df.index, series["buy"], series["sell"])
    last = 0
    for value in signal.to_numpy():
        if value:
            last = int(value)
    ready = all(item["ok"] for item in checks[:4]) and checks[7]["ok"]
    if buy_today:
        status, status_name = "match", "今天符合"
    elif last == 1:
        status, status_name = "hold", "按这套还拿着"
    elif ready:
        status, status_name = "near", "强势，等回踩"
    else:
        status, status_name = "no", "不符合"

    def num(name, digits=3):
        value = series[name].iloc[i]
        if value != value:
            return None
        return round(float(value), digits)

    return {
        "status": status,
        "status_name": status_name,
        "checks": checks,
        "price": round(float(df["c"].iloc[i]), 3),
        "date": int(df["ts"].iloc[i]) if "ts" in df.columns else None,
        "ema9": num("e9"), "ema21": num("e21"), "ema50": num("e50"), "adr": num("adr", 4),
    }


def _ema_pullback(df, p):
    series = pullback_series(df, p)
    return _edges(df.index, series["buy"], series["sell"])


def _cross_group(df, p):
    close = df["c"].astype(float)
    dif, dea, _hist = macd(close)
    line = rsi(close, 14)
    volume_line = obv(close, df["v"].astype(float))
    trend = (dif > dea) & (dif > 0)
    swing = line > float(p["rsi_min"])
    money = volume_line > volume_line.shift(int(p["obv_n"]))
    agree = (trend & swing & money).fillna(False).astype(bool)
    trend_on = trend.fillna(False).astype(bool)
    buy = agree & ~agree.shift(1, fill_value=False)
    sell = trend_on.shift(1, fill_value=False) & ~trend_on
    return _edges(df.index, buy, sell)


STRATEGIES = [
    Strategy(
        "ma_cross", "双均线交叉", "趋势",
        "短均线上穿长均线买入，下穿卖出。",
        "震荡市里会来回打脸。均线只确认已经发生的趋势，不能用来猜顶底。",
        {"fast": 10, "slow": 30},
        [{"fast": 5, "slow": 20}, {"fast": 10, "slow": 30}, {"fast": 20, "slow": 60}],
        _ma,
    ),
    Strategy(
        "macd_zero", "MACD 零轴交叉", "趋势",
        "DIF 上穿 0 买入，下穿 0 卖出。",
        "零轴下的金叉多半是反弹，不是反转。单边行情里背离可以连续出现。",
        {"fast": 12, "slow": 26, "signal": 9},
        [{"fast": 12, "slow": 26, "signal": 9}, {"fast": 6, "slow": 13, "signal": 5}],
        _macd_zero,
    ),
    Strategy(
        "turtle", "唐奇安突破（海龟）", "趋势",
        "收盘突破过去 20 根的最高价买入，跌破过去 10 根的最低价卖出。通道不含当前这根。",
        "震荡市会连续假突破。海龟这一类胜率往往不高，靠少数大赢的单子。",
        {"entry": 20, "exit": 10},
        [{"entry": 20, "exit": 10}, {"entry": 55, "exit": 20}],
        _turtle,
    ),
    Strategy(
        "adx_trend", "ADX 过滤的均线", "趋势",
        "只在 ADX 高于 25 时接受均线金叉，死叉照常卖出。",
        "ADX 滞后。趋势刚启动时它经常还没过 25，会错过开头。",
        {"fast": 10, "slow": 30, "adx_n": 14, "adx_min": 25},
        [
            {"fast": 10, "slow": 30, "adx_n": 14, "adx_min": 20},
            {"fast": 10, "slow": 30, "adx_n": 14, "adx_min": 25},
            {"fast": 10, "slow": 30, "adx_n": 14, "adx_min": 30},
        ],
        _adx_trend,
    ),
    Strategy(
        "boll_revert", "布林带回归", "回归",
        "收盘跌破下轨买入，回到中轨卖出。",
        "用在趋势股上会把主升浪卖飞，下跌趋势里会一路接飞刀。",
        {"n": 20, "mult": 2.0},
        [{"n": 20, "mult": 2.0}, {"n": 20, "mult": 2.5}],
        _boll_revert,
    ),
    Strategy(
        "rsi_revert", "RSI 超买超卖", "回归",
        "RSI 跌破 30 买入，升破 70 卖出。",
        "趋势市里 RSI 可以在超买或超卖区停留很久。",
        {"n": 14, "low": 30, "high": 70},
        [
            {"n": 6, "low": 30, "high": 70},
            {"n": 14, "low": 30, "high": 70},
            {"n": 24, "low": 20, "high": 80},
        ],
        _rsi_revert,
    ),
    Strategy(
        "kdj_volume", "KDJ 低位金叉放量", "回归",
        "K 上穿 D 且 K 低于 30，同时成交量大于前 5 根均量，才买入。高位死叉卖出。",
        "强势股的 KDJ 会长期停在高位，超买不是卖点。",
        {"n": 9, "low": 30, "high": 70},
        [{"n": 9, "low": 30, "high": 70}, {"n": 9, "low": 20, "high": 80}],
        _kdj_volume,
    ),
    Strategy(
        "boll_squeeze", "布林收口突破", "突破",
        "带宽处于近窗口最低的 20% 之后，收盘突破上轨买入，跌回中轨卖出。",
        "收口之后的方向不一定向上。假突破要靠止损，不靠再等一次收口。",
        {"n": 20, "mult": 2.0, "window": 126, "pct": 0.2, "lookback": 20},
        [
            {"n": 20, "mult": 2.0, "window": 126, "pct": 0.2, "lookback": 20},
            {"n": 20, "mult": 2.0, "window": 60, "pct": 0.2, "lookback": 10},
        ],
        _squeeze,
    ),
    Strategy(
        "cross_group", "跨组共振", "组合",
        "趋势（MACD 在零轴上且 DIF>DEA）、摆动（RSI>50）、量能（OBV 高于数根前）三者同时成立才买入。趋势条件消失就卖出。",
        "三个摆动指标一起超卖不算共振，那是同一件事算了三遍。这里必须是不同的三组。",
        {"rsi_min": 50, "obv_n": 5},
        [{"rsi_min": 50, "obv_n": 5}, {"rsi_min": 55, "obv_n": 10}],
        _cross_group,
    ),
    Strategy(
        "ema_pullback", "强势回踩", "趋势",
        "9/21/50 指数均线向上排列，突破 20 根高点后，第一次收盘站回 9 日均线时买入；收盘跌破 9 日均线卖出。只做 20 日平均波幅至少 3.5% 的股票。",
        "这是日线简化：没有盘中 5 分钟进场，没有锚定 VWAP，也没有题材过滤。止损只看收盘跌破 9 日均线，胜率通常不高，靠少数大的盈利。波动小的股票不会出信号。",
        PULLBACK_DEFAULTS,
        [PULLBACK_DEFAULTS],
        _ema_pullback,
        solo=True,
    ),
]

BY_ID = {item.id: item for item in STRATEGIES}


def get_strategy(sid: str) -> Strategy:
    if sid not in BY_ID:
        raise KeyError(sid)
    return BY_ID[sid]

"""The 21 indicators, using the Chinese-software conventions in PLAN.md.

EMA uses ewm(span, adjust=False). Wilder smoothing is seeded with a simple
average. K and D start at 50. Bollinger uses the population standard deviation.
The MACD bar is 2*(DIF-DEA).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

DOCS = [
    {"id": "sma", "name": "SMA 简单均线", "group": "趋势", "params": "5/10/20/60/120/250",
     "formula": "收盘价 n 日算术平均", "use": "趋势过滤、止损参考", "fails": "震荡市假信号多"},
    {"id": "ema", "name": "EMA 指数均线", "group": "趋势", "params": "n，alpha=2/(n+1)",
     "formula": "EMA = alpha*收盘 + (1-alpha)*上一根", "use": "比 SMA 更快", "fails": "参数敏感"},
    {"id": "wma", "name": "WMA 加权均线", "group": "趋势", "params": "n",
     "formula": "权重 1..n，越近越大", "use": "短周期更灵敏", "fails": "噪音大"},
    {"id": "macd", "name": "MACD", "group": "趋势", "params": "12/26/9",
     "formula": "DIF=EMA12-EMA26；DEA=EMA(DIF,9)；柱=2*(DIF-DEA)",
     "use": "零轴上下金叉、背离", "fails": "单边趋势里会钝化"},
    {"id": "rsi", "name": "RSI", "group": "摆动", "params": "6/12/14/24",
     "formula": "RS=Wilder 均涨幅/均跌幅，RSI=100-100/(1+RS)",
     "use": "超买超卖、背离、50 轴", "fails": "趋势市会长期钝化"},
    {"id": "kdj", "name": "KDJ", "group": "摆动", "params": "9/3/3",
     "formula": "RSV=(C-LLV)/(HHV-LLV)*100；K=2/3K+1/3RSV；D 同理；J=3K-2D。K、D 从 50 起步",
     "use": "低位金叉、高位死叉", "fails": "强势股会长期高于 80"},
    {"id": "boll", "name": "BOLL 布林带", "group": "波动", "params": "20/2",
     "formula": "中轨=SMA20，上下轨=中轨±2 倍总体标准差（ddof=0）",
     "use": "开口、收口、贴轨", "fails": "趋势股上会把主升浪卖飞"},
    {"id": "atr", "name": "ATR", "group": "波动", "params": "14/20",
     "formula": "TR=max(高-低, |高-昨收|, |低-昨收|)，再做 Wilder 平滑",
     "use": "止损距离和仓位，不表示方向", "fails": "本身没有方向"},
    {"id": "donchian", "name": "唐奇安通道", "group": "趋势", "params": "20/10",
     "formula": "上轨=近 20 根最高价，下轨=近 10 根最低价（不含当前这根）",
     "use": "突破入场、反向退出", "fails": "震荡市连续假突破"},
    {"id": "adx", "name": "ADX", "group": "趋势", "params": "14",
     "formula": "+DI/-DI 来自方向运动和 ATR，ADX 是 DX 的 Wilder 平滑",
     "use": "大于 25 视为有趋势，小于 20 视为震荡", "fails": "滞后"},
    {"id": "obv", "name": "OBV", "group": "量能", "params": "-",
     "formula": "上涨日加成交量，下跌日减成交量，平盘不变，累加",
     "use": "确认趋势、看背离", "fails": "一根大阳或大阴权重很大"},
    {"id": "mfi", "name": "MFI", "group": "量能", "params": "14",
     "formula": "典型价=(高+低+收)/3，按涨跌把典型价×成交量分成正负，再按 RSI 的方式算",
     "use": "资金超买超卖，80/20", "fails": "和 RSI 高度相关，不要当成独立确认"},
    {"id": "cmf", "name": "CMF", "group": "量能", "params": "20",
     "formula": "sum(MFV,20)/sum(成交量,20)。高低相等时这根的资金流记 0",
     "use": "大于 0.1 视为资金流入", "fails": "一字板必须避免除零"},
    {"id": "vol_ratio", "name": "量比", "group": "量能", "params": "5",
     "formula": "本根成交量 / 前 5 根成交量的平均",
     "use": "放量异动", "fails": "开盘前几分钟噪音大"},
    {"id": "turnover", "name": "换手率", "group": "量能", "params": "-",
     "formula": "直接用 K 线里的 turnover_rate，不自己除股本",
     "use": "活跃度", "fails": "次新和小盘股要单独看"},
    {"id": "cci", "name": "CCI", "group": "摆动", "params": "14",
     "formula": "(典型价-SMA(典型价)) / (0.015×平均绝对偏差)",
     "use": "突破 ±100", "fails": "极端行情会失真"},
    {"id": "wr", "name": "WR 威廉", "group": "摆动", "params": "10",
     "formula": "(HHV-收盘)/(HHV-LLV)×100",
     "use": "超买超卖。数值高是超卖", "fails": "和 KDJ 是同一类"},
    {"id": "roc", "name": "ROC", "group": "动量", "params": "12",
     "formula": "收盘 / n 根前的收盘 × 100",
     "use": "动量", "fails": "跳空很敏感"},
    {"id": "trix", "name": "TRIX", "group": "趋势", "params": "12",
     "formula": "收盘的三重 EMA 的一日变化率（百分比）",
     "use": "过滤震荡", "fails": "信号很慢"},
    {"id": "psy", "name": "PSY 心理线", "group": "情绪", "params": "12",
     "formula": "n 根里上涨根数 / n × 100",
     "use": "高于 75 视为过热", "fails": "样本短"},
    {"id": "bias", "name": "BIAS 乖离", "group": "摆动", "params": "6/12/24",
     "formula": "(收盘-均线)/均线×100",
     "use": "超买超卖、回归", "fails": "强趋势里偏离可以一直维持"},
]


def wilder(series: pd.Series, n: int) -> pd.Series:
    """Seed with the simple average of the first n finite values, then Wilder."""
    values = series.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    if n <= 0:
        return pd.Series(out, index=series.index)
    acc = None
    seen: list[float] = []
    started = -1
    for i, value in enumerate(values):
        if not np.isfinite(value):
            if acc is None:
                continue
            out[i] = np.nan
            acc = None
            seen = []
            continue
        if acc is None:
            seen.append(float(value))
            if len(seen) == n:
                acc = float(np.mean(seen))
                started = i
                out[i] = acc
            continue
        acc = (acc * (n - 1) + float(value)) / n
        out[i] = acc
    if started < 0:
        return pd.Series(out, index=series.index)
    return pd.Series(out, index=series.index)


def ema(series: pd.Series, n: int) -> pd.Series:
    return series.astype(float).ewm(span=n, adjust=False).mean()


def sma(series: pd.Series, n: int) -> pd.Series:
    return series.astype(float).rolling(n).mean()


def wma(series: pd.Series, n: int) -> pd.Series:
    weights = np.arange(1, n + 1, dtype=float)
    weights = weights / weights.sum()
    values = series.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) >= n:
        # numpy flips the kernel, so pass weights reversed to keep weight 1 on the oldest bar.
        out[n - 1:] = np.convolve(np.nan_to_num(values, nan=0.0), weights[::-1], mode="valid")
    return pd.Series(out, index=series.index)


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    dif = ema(close, fast) - ema(close, slow)
    dea = ema(dif, signal)
    hist = 2 * (dif - dea)
    return dif, dea, hist


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    delta = close.astype(float).diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    gain.iloc[0] = np.nan
    loss.iloc[0] = np.nan
    avg_gain = wilder(gain, n)
    avg_loss = wilder(loss, n)
    rs = avg_gain / avg_loss.replace(0, np.nan)
    result = 100 - 100 / (1 + rs)
    result = result.where(avg_loss != 0, 100)
    result = result.where(~(avg_gain.isna() | avg_loss.isna()), np.nan)
    return result


def kdj(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 9):
    lowest = low.rolling(n).min()
    highest = high.rolling(n).max()
    span = highest - lowest
    rsv = (close - lowest) / span.replace(0, np.nan) * 100
    k_val = 50.0
    d_val = 50.0
    ks = []
    ds = []
    started = False
    for value in rsv.to_numpy(dtype=float):
        if not np.isfinite(value):
            ks.append(np.nan)
            ds.append(np.nan)
            continue
        if not started:
            k_val = 50.0
            d_val = 50.0
            started = True
        k_val = (2.0 / 3.0) * k_val + (1.0 / 3.0) * float(value)
        d_val = (2.0 / 3.0) * d_val + (1.0 / 3.0) * k_val
        ks.append(k_val)
        ds.append(d_val)
    k = pd.Series(ks, index=close.index)
    d = pd.Series(ds, index=close.index)
    j = 3 * k - 2 * d
    return k, d, j


def boll(close: pd.Series, n: int = 20, mult: float = 2.0):
    mid = sma(close, n)
    std = close.astype(float).rolling(n).std(ddof=0)
    up = mid + mult * std
    low = mid - mult * std
    width = (up - low) / mid.replace(0, np.nan)
    percent_b = (close - low) / (up - low).replace(0, np.nan)
    return mid, up, low, percent_b, width


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    prev = close.shift(1)
    spans = pd.concat([
        high - low,
        (high - prev).abs(),
        (low - prev).abs(),
    ], axis=1)
    tr = spans.max(axis=1)
    tr.iloc[0] = float(high.iloc[0] - low.iloc[0])
    return tr


def atr(high, low, close, n: int = 14) -> pd.Series:
    return wilder(true_range(high, low, close), n)


def donchian(high: pd.Series, low: pd.Series, entry: int = 20, exit_n: int = 10):
    upper = high.rolling(entry).max().shift(1)
    lower = low.rolling(exit_n).min().shift(1)
    return upper, lower


def adx(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14):
    up = high.diff()
    down = -low.diff()
    plus_dm = pd.Series(
        np.where((up > down) & (up > 0), up, 0.0), index=high.index, dtype=float
    )
    minus_dm = pd.Series(
        np.where((down > up) & (down > 0), down, 0.0), index=high.index, dtype=float
    )
    plus_dm.iloc[0] = np.nan
    minus_dm.iloc[0] = np.nan
    atr_n = atr(high, low, close, n)
    plus_di = 100 * wilder(plus_dm, n) / atr_n.replace(0, np.nan)
    minus_di = 100 * wilder(minus_dm, n) / atr_n.replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return plus_di, minus_di, wilder(dx, n)


def obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    direction = np.sign(close.astype(float).diff()).fillna(0)
    return (direction * volume.astype(float).fillna(0)).cumsum()


def mfi(high, low, close, volume, n: int = 14) -> pd.Series:
    typical = (high + low + close) / 3
    flow = typical * volume.astype(float).fillna(0)
    delta = typical.diff()
    positive = flow.where(delta > 0, 0.0)
    negative = flow.where(delta < 0, 0.0)
    pos = positive.rolling(n).sum()
    neg = negative.rolling(n).sum()
    ratio = pos / neg.replace(0, np.nan)
    result = 100 - 100 / (1 + ratio)
    return result.where(neg != 0, 100.0)


def cmf(high, low, close, volume, n: int = 20) -> pd.Series:
    span = (high - low).astype(float)
    multiplier = np.where(span.to_numpy() == 0, 0.0, ((close - low) - (high - close)) / span.replace(0, np.nan))
    mfv = pd.Series(multiplier, index=close.index).fillna(0) * volume.astype(float).fillna(0)
    denom = volume.astype(float).fillna(0).rolling(n).sum()
    return mfv.rolling(n).sum() / denom.replace(0, np.nan)


def volume_ratio(volume: pd.Series, n: int = 5) -> pd.Series:
    baseline = volume.astype(float).shift(1).rolling(n).mean()
    return volume.astype(float) / baseline.replace(0, np.nan)


def cci(high, low, close, n: int = 14) -> pd.Series:
    typical = (high + low + close) / 3.0
    mean = typical.rolling(n).mean()

    def _mad(window):
        return float(np.mean(np.abs(window - window.mean())))

    mad = typical.rolling(n).apply(_mad, raw=True)
    safe = mad.where(mad != 0)
    result = (typical - mean) / (0.015 * safe)
    result = result.where(mad != 0, 0.0)
    return result.where(mad.notna())


def williams_r(high, low, close, n: int = 10) -> pd.Series:
    highest = high.rolling(n).max()
    lowest = low.rolling(n).min()
    return (highest - close) / (highest - lowest).replace(0, np.nan) * 100


def roc(close: pd.Series, n: int = 12) -> pd.Series:
    return close.astype(float) / close.astype(float).shift(n) * 100


def trix(close: pd.Series, n: int = 12) -> pd.Series:
    triple = ema(ema(ema(close, n), n), n)
    return (triple - triple.shift(1)) / triple.shift(1).replace(0, np.nan) * 100


def psy(close: pd.Series, n: int = 12) -> pd.Series:
    up = (close.astype(float).diff() > 0).astype(float)
    return up.rolling(n).sum() / n * 100


def bias(close: pd.Series, n: int) -> pd.Series:
    mean = sma(close, n)
    return (close.astype(float) - mean) / mean.replace(0, np.nan) * 100


def compute(df: pd.DataFrame) -> dict[str, pd.Series]:
    """Every indicator, aligned to df. Missing inputs stay NaN."""
    high = df["h"].astype(float)
    low = df["l"].astype(float)
    close = df["c"].astype(float)
    volume = df["v"].astype(float) if "v" in df else pd.Series(0.0, index=df.index)
    turnover = df["turnover_rate"].astype(float) if "turnover_rate" in df else pd.Series(np.nan, index=df.index)
    dif, dea, hist = macd(close)
    k, d, j = kdj(high, low, close)
    mid, up, down, percent_b, width = boll(close)
    plus_di, minus_di, adx_line = adx(high, low, close)
    d_high, d_low = donchian(high, low)
    return {
        "sma5": sma(close, 5), "sma10": sma(close, 10), "sma20": sma(close, 20),
        "sma60": sma(close, 60), "sma120": sma(close, 120), "sma250": sma(close, 250),
        "ema9": ema(close, 9), "ema12": ema(close, 12), "ema20": ema(close, 20),
        "ema21": ema(close, 21), "ema26": ema(close, 26), "ema50": ema(close, 50),
        "wma20": wma(close, 20),
        "dif": dif, "dea": dea, "macd": hist,
        "rsi6": rsi(close, 6), "rsi12": rsi(close, 12), "rsi14": rsi(close, 14), "rsi24": rsi(close, 24),
        "k": k, "d": d, "j": j,
        "boll_mid": mid, "boll_up": up, "boll_low": down, "boll_b": percent_b, "boll_width": width,
        "atr14": atr(high, low, close, 14), "atr20": atr(high, low, close, 20),
        "donchian_high": d_high, "donchian_low": d_low,
        "plus_di": plus_di, "minus_di": minus_di, "adx": adx_line,
        "obv": obv(close, volume),
        "mfi": mfi(high, low, close, volume),
        "cmf": cmf(high, low, close, volume),
        "vol_ratio": volume_ratio(volume),
        "turnover": turnover,
        "cci": cci(high, low, close, 14),
        "wr": williams_r(high, low, close, 10),
        "roc": roc(close, 12),
        "trix": trix(close, 12),
        "psy": psy(close, 12),
        "bias6": bias(close, 6), "bias12": bias(close, 12), "bias24": bias(close, 24),
    }


CHART_LINES = [
    "sma5", "sma10", "sma20", "sma60", "ema9", "ema21", "ema50", "ema20",
    "boll_mid", "boll_up", "boll_low",
    "dif", "dea", "macd", "rsi14", "k", "d", "j",
    "atr14", "adx", "obv", "cmf", "vol_ratio",
]

"""Explain a strategy with real trades on one stock, in plain Chinese."""

from __future__ import annotations

import pandas as pd

from .backtest import DISCLAIMER, run_backtest
from .indicators import adx as adx_fn
from .indicators import atr as atr_fn
from .indicators import boll, donchian, ema, kdj, macd, obv, rsi, sma, volume_ratio
from .strategies import get_strategy
from .util import date_str

HOW = {
    "ma_cross": "看两条均线：短的反应快，长的反应慢。短线从下面穿上长线，说明最近的价格开始高于更长时间的平均成本，趋势可能转强。",
    "macd_zero": "MACD 的 DIF 是快慢两条指数均线的差。DIF 从负变正（上穿 0 轴）说明短期均价重新高于长期均价。",
    "turtle": "唐奇安通道的上轨是过去 20 根K线的最高价。收盘突破它，代表价格创了一个月新高，海龟交易法就在这里追进；跌破过去 10 根最低价就走。",
    "adx_trend": "先用 ADX 判断有没有趋势（大于 25 才算有），再用均线金叉进场。过滤掉震荡市里的假金叉。",
    "boll_revert": "布林带下轨 = 20 根均价减 2 倍标准差。跌破下轨表示价格离均值很远，赌它会回到中轨。",
    "rsi_revert": "RSI 衡量最近涨的力量和跌的力量。低于 30 代表跌过头，高于 70 代表涨过头。",
    "kdj_volume": "KDJ 的 K 线在低位上穿 D 线，说明价格从近期低点反弹；再要求放量，代表有人真的在买。",
    "boll_squeeze": "布林带变得很窄（收口）表示市场在蓄力。收口之后第一次突破上轨，往往是新一段行情的开始。",
    "cross_group": "趋势、动能、资金三类指标各取一个，三者同时同意才买：MACD 在 0 轴上、RSI 大于 50、OBV 在上升。",
    "ema_pullback": "先要 9、21、50 三条指数均线向上排列，并且股价刚创过 20 根新高。不在创新高当天买，等它第一次回到 9 日均线、收盘又站回去再买。收盘跌破 9 日均线就卖。波动太小的股票直接跳过。",
}


def _value(series: pd.Series, index: int):
    if series is None or index < 0 or index >= len(series):
        return None
    value = series.iloc[index]
    return None if pd.isna(value) else float(value)


def _fmt(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}"


def _lines(frame: pd.DataFrame, sid: str, params: dict) -> dict[str, pd.Series]:
    close = frame["c"].astype(float)
    high = frame["h"].astype(float)
    low = frame["l"].astype(float)
    volume = frame["v"].astype(float)
    if sid in ("ma_cross", "adx_trend"):
        lines = {
            f"SMA{params['fast']}": sma(close, int(params["fast"])),
            f"SMA{params['slow']}": sma(close, int(params["slow"])),
        }
        if sid == "adx_trend":
            lines["ADX"] = adx_fn(high, low, close, int(params["adx_n"]))[2]
        return lines
    if sid == "macd_zero":
        dif, dea, _ = macd(close, int(params["fast"]), int(params["slow"]), int(params["signal"]))
        return {"DIF": dif, "DEA": dea}
    if sid == "turtle":
        upper, lower = donchian(high, low, int(params["entry"]), int(params["exit"]))
        return {f"{params['entry']}根最高": upper, f"{params['exit']}根最低": lower}
    if sid in ("boll_revert", "boll_squeeze"):
        mid, up, down, _b, width = boll(close, int(params["n"]), float(params["mult"]))
        lines = {"上轨": up, "中轨": mid, "下轨": down}
        if sid == "boll_squeeze":
            lines["带宽"] = width
        return lines
    if sid == "rsi_revert":
        return {f"RSI{params['n']}": rsi(close, int(params["n"]))}
    if sid == "kdj_volume":
        k, d, _j = kdj(high, low, close, int(params["n"]))
        return {"K": k, "D": d, "量比": volume_ratio(volume)}
    if sid == "ema_pullback":
        return {"EMA9": ema(close, 9), "EMA21": ema(close, 21), "EMA50": ema(close, 50)}
    if sid == "cross_group":
        dif, dea, _ = macd(close)
        return {"DIF": dif, "DEA": dea, "RSI14": rsi(close, 14), "OBV": obv(close, volume)}
    return {}


OVERLAY = {"SMA", "EMA", "上轨", "中轨", "下轨", "根最高", "根最低"}


def _is_overlay(name: str) -> bool:
    return any(token in name for token in OVERLAY)


def _reason(sid: str, side: str, lines: dict[str, pd.Series], j: int, params: dict) -> str:
    def v(name, digits=2):
        return _fmt(_value(lines.get(name), j), digits)

    if sid in ("ma_cross", "adx_trend"):
        fast, slow = f"SMA{params['fast']}", f"SMA{params['slow']}"
        verb = "上穿" if side == "buy" else "下穿"
        text = f"{params['fast']} 根均线（{v(fast)}）{verb} {params['slow']} 根均线（{v(slow)}）"
        if sid == "adx_trend" and side == "buy":
            text += f"，同时 ADX = {v('ADX', 1)}，高于 {params['adx_min']}"
        return text
    if sid == "macd_zero":
        return f"DIF = {v('DIF', 3)}，{'由负转正，上穿 0 轴' if side == 'buy' else '由正转负，跌破 0 轴'}"
    if sid == "turtle":
        if side == "buy":
            return f"收盘突破过去 {params['entry']} 根的最高价 {v(str(params['entry']) + '根最高')}"
        return f"收盘跌破过去 {params['exit']} 根的最低价 {v(str(params['exit']) + '根最低')}"
    if sid == "boll_revert":
        if side == "buy":
            return f"收盘跌破布林下轨 {v('下轨')}，离中轨 {v('中轨')} 很远"
        return f"收盘回到布林中轨 {v('中轨')}"
    if sid == "boll_squeeze":
        if side == "buy":
            return f"布林带刚收口（带宽 {v('带宽', 3)}），收盘突破上轨 {v('上轨')}"
        return f"收盘跌回中轨 {v('中轨')} 以下"
    if sid == "rsi_revert":
        name = f"RSI{params['n']}"
        if side == "buy":
            return f"{name} = {v(name, 1)}，跌破 {params['low']}，属于超卖"
        return f"{name} = {v(name, 1)}，升破 {params['high']}，属于超买"
    if sid == "kdj_volume":
        if side == "buy":
            return f"K（{v('K', 1)}）在低位上穿 D（{v('D', 1)}），量比 {v('量比')} 大于 1"
        return f"K（{v('K', 1)}）在高位下穿 D（{v('D', 1)}）"
    if sid == "ema_pullback":
        if side == "buy":
            return f"突破后第一次回到均线：收盘 {v('EMA9')} 站上 EMA9，且 EMA9 > EMA21（{v('EMA21')}）> EMA50（{v('EMA50')}）"
        return f"收盘跌破 EMA9（{v('EMA9')}）"
    if sid == "cross_group":
        if side == "buy":
            return f"三组同时同意：DIF {v('DIF', 3)} > DEA {v('DEA', 3)} 且在 0 轴上，RSI = {v('RSI14', 1)} > {params['rsi_min']}，OBV 在上升"
        return "MACD 趋势条件消失（DIF 跌回 DEA 下方或 0 轴下方）"
    return "信号出现"


def strategy_example(store, sid: str, code: str, k: str, costs: dict, bars: int = 400) -> dict:
    strategy = get_strategy(sid)
    rows = store.candles(code, k)
    if len(rows) < 80:
        return {
            "empty": True,
            "message": "这只股票的本地K线不够（至少 80 根）。先在总览勾选监控并等下载完成。",
            "how": HOW.get(sid, ""),
            "strategy": strategy.public(),
        }
    rows = rows[-max(bars + 260, 600):]
    frame = pd.DataFrame(rows).reset_index(drop=True)
    params = dict(strategy.defaults)
    signal = strategy.signal(frame, params)
    atr = atr_fn(frame["h"].astype(float), frame["l"].astype(float), frame["c"].astype(float), 14)
    result = run_backtest(frame, signal, code, costs, None, 100_000, atr=atr)
    lines = _lines(frame, sid, params)
    start = max(0, len(frame) - bars)
    view = frame.iloc[start:].reset_index(drop=True)
    first_ts = int(view["ts"].iloc[0])
    trades = [trade for trade in result["trades"] if trade["entry_ts"] >= first_ts]
    stories = []
    for trade in trades[-6:]:
        j_in = trade["entry_index"]
        j_out = trade["exit_index"]
        stories.append({
            "entry_ts": trade["entry_ts"],
            "exit_ts": trade["exit_ts"],
            "pnl_pct": trade["pnl_pct"],
            "buy": f"{date_str(frame['ts'].iloc[j_in])} 收盘：{_reason(sid, 'buy', lines, j_in, params)}。"
                   f"下一根开盘 {trade['entry']:.3f} 买入。",
            "sell": f"{date_str(frame['ts'].iloc[j_out])} 收盘：{_reason(sid, 'sell', lines, j_out, params)}。"
                    f"下一根开盘 {trade['exit']:.3f} 卖出。",
        })
    best = max(stories, key=lambda item: item["pnl_pct"]) if stories else None
    worst = min(stories, key=lambda item: item["pnl_pct"]) if stories else None
    out_lines = {}
    for name, series in lines.items():
        values = series.iloc[start:].reset_index(drop=True)
        out_lines[name] = {
            "overlay": _is_overlay(name),
            "points": [
                {"time": int(view["ts"].iloc[i]), "value": float(values.iloc[i])}
                for i in range(len(view)) if not pd.isna(values.iloc[i])
            ],
        }
    markers = []
    for trade in trades:
        markers.append({"time": trade["entry_ts"], "side": "buy"})
        markers.append({"time": trade["exit_ts"], "side": "sell"})
    wins = [trade for trade in trades if trade["pnl_pct"] > 0]
    return {
        "empty": False,
        "disclaimer": DISCLAIMER,
        "strategy": strategy.public(),
        "how": HOW.get(sid, ""),
        "code": code,
        "k": k,
        "candles": [
            {
                "time": int(view["ts"].iloc[i]),
                "open": float(view["o"].iloc[i]),
                "high": float(view["h"].iloc[i]),
                "low": float(view["l"].iloc[i]),
                "close": float(view["c"].iloc[i]),
            }
            for i in range(len(view))
        ],
        "lines": out_lines,
        "markers": markers,
        "stories": stories,
        "best": best,
        "worst": worst,
        "summary": {
            "n": len(trades),
            "wins": len(wins),
            "total": sum(trade["pnl_pct"] for trade in trades),
        },
        "params": params,
    }

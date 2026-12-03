"""AI investment plan.

The program does all the arithmetic first: volume, volatility, a bull/bear
tally, the lab's timing plans and the option structures with their costs.
The AI picks a direction, a timing plan and a structure from those lists and
explains why. Whatever it writes, the legs, prices and amounts shown to the
user come from the program.
"""

from __future__ import annotations

import json
import math
import re

import numpy as np
import pandas as pd

from .backtest import DISCLAIMER, lot_of, market_of
from .indicators import compute, obv
from .lab import plan_detail
from .options import HIGH_HEDGE_COST, STRUCTURE_FIT, STRUCTURE_NAME, build_structures
from .prompt import build_prompt
from .states import STATE_NAME, annotate
from .util import date_str

DIRECTIONS = {"up": "看涨", "down": "看跌", "range": "震荡", "unclear": "不明"}
CONFIDENCE = {"high": "高", "medium": "中", "low": "低"}
LEVELS = {"standard": "标准仓位", "light": "轻仓（标准的一半）", "none": "不开新仓"}
VOLUME_VERDICTS = ("放量上涨", "缩量上涨", "放量下跌", "缩量下跌", "量价背离", "量能平稳")
MAX_PLANS = 8


def _f(value, digits: int = 2) -> str:
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "无"
    return f"{float(value):,.{digits}f}"


def _p(value, digits: int = 1) -> str:
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "无"
    return f"{float(value) * 100:+.{digits}f}%"


def _val(series: pd.Series, i: int = -1) -> float | None:
    try:
        value = float(series.iloc[i])
    except (IndexError, TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def volume_read(frame: pd.DataFrame) -> dict:
    close = frame["c"].astype(float)
    volume = frame["v"].astype(float).fillna(0)
    n = len(frame)
    avg5 = float(volume.iloc[-5:].mean())
    avg20 = float(volume.iloc[-20:].mean())
    avg60 = float(volume.iloc[-60:].mean()) if n >= 60 else float(volume.mean())
    prev20 = float(volume.iloc[-21:-1].mean()) if n > 21 else avg20
    last_ratio = float(volume.iloc[-1]) / prev20 if prev20 else None
    r5_20 = avg5 / avg20 if avg20 else None
    r20_60 = avg20 / avg60 if avg60 else None
    change = close.diff()
    window = slice(max(1, n - 20), n)
    up_vol = float(volume.iloc[window][change.iloc[window] > 0].sum())
    down_vol = float(volume.iloc[window][change.iloc[window] < 0].sum())
    up_share = up_vol / (up_vol + down_vol) if up_vol + down_vol else None
    base = volume.shift(1).rolling(20).mean()
    spikes = []
    for i in range(max(1, n - 30), n):
        b = base.iloc[i]
        if b and b == b and volume.iloc[i] > 2 * b:
            spikes.append({
                "ts": int(frame["ts"].iloc[i]),
                "date": date_str(frame["ts"].iloc[i]),
                "ratio": float(volume.iloc[i] / b),
                "change": float(close.iloc[i] / close.iloc[i - 1] - 1),
            })
    on_balance = obv(close, volume)
    price_20 = float(close.iloc[-1] / close.iloc[-21] - 1) if n > 21 else None
    obv_20 = float(on_balance.iloc[-1] - on_balance.iloc[-21]) if n > 21 else None
    divergence = None
    if price_20 is not None and obv_20 is not None:
        if price_20 > 0.03 and obv_20 < 0:
            divergence = "价格 20 根涨了，但 OBV 在下降：上涨没有成交量配合（顶背离迹象）"
        elif price_20 < -0.03 and obv_20 > 0:
            divergence = "价格 20 根跌了，但 OBV 在上升：有资金在低位承接（底背离迹象）"
    price_10 = float(close.iloc[-1] / close.iloc[-11] - 1) if n > 11 else 0.0
    if divergence:
        verdict = "量价背离"
    elif price_10 > 0.02 and (r5_20 or 0) > 1.2:
        verdict = "放量上涨"
    elif price_10 > 0.02 and (r5_20 or 1) < 0.85:
        verdict = "缩量上涨"
    elif price_10 < -0.02 and (r5_20 or 0) > 1.2:
        verdict = "放量下跌"
    elif price_10 < -0.02 and (r5_20 or 1) < 0.85:
        verdict = "缩量下跌"
    else:
        verdict = "量能平稳"
    lines = [
        f"程序判断：{verdict}（最近 10 根价格 {_p(price_10)}，5 日均量 / 20 日均量 = {_f(r5_20)}）",
        f"最新一根成交量是前 20 根平均的 {_f(last_ratio)} 倍",
        f"20 日均量 / 60 日均量 = {_f(r20_60)}（大于 1 = 近期比过去活跃）",
        f"最近 20 根里，上涨日成交量占 {_f((up_share or 0) * 100, 0)}%（大于 55% 说明买盘更主动）" if up_share is not None else "上涨日成交量占比：无",
    ]
    if spikes:
        text = "；".join(f"{s['date']} 量是平时 {s['ratio']:.1f} 倍、当日 {_p(s['change'])}" for s in spikes[-4:])
        lines.append(f"最近 30 根的放量日（量大于 20 日均量 2 倍）：{text}")
    else:
        lines.append("最近 30 根没有成交量超过 20 日均量 2 倍的日子")
    if divergence:
        lines.append(divergence)
    return {
        "verdict": verdict, "avg5": avg5, "avg20": avg20, "avg60": avg60, "last_ratio": last_ratio,
        "r5_20": r5_20, "r20_60": r20_60, "up_share": up_share, "spikes": spikes,
        "divergence": divergence, "price_10": price_10, "lines": lines,
    }


def volatility_read(frame: pd.DataFrame, atr_value: float | None) -> dict:
    close = frame["c"].astype(float)
    returns = np.log(close).diff()
    hv20 = _val(returns.rolling(20).std() * math.sqrt(252))
    hv60 = _val(returns.rolling(60).std() * math.sqrt(252))
    history = (returns.rolling(20).std() * math.sqrt(252)).iloc[-252:].dropna()
    pct = float((history < hv20).mean()) if hv20 is not None and len(history) > 20 else None
    atr_pct = atr_value / float(close.iloc[-1]) if atr_value else None
    level = "无"
    if pct is not None:
        level = "很高" if pct >= 0.8 else "偏高" if pct >= 0.6 else "偏低" if pct <= 0.3 else "正常"
    lines = [
        f"20 日历史波动率（年化）{_f((hv20 or 0) * 100, 1)}%，60 日 {_f((hv60 or 0) * 100, 1)}%",
        f"20 日波动率在过去一年里的百分位：{_f((pct or 0) * 100, 0)}%（{level}；越高说明最近越动荡，期权也越贵）",
        f"ATR14 = {_f(atr_value, 3)}，约等于股价的 {_f((atr_pct or 0) * 100, 2)}%（每天大约这么大的波动）",
    ]
    return {"hv20": hv20, "hv60": hv60, "hv_pct": pct, "atr": atr_value, "atr_pct": atr_pct, "level": level, "lines": lines}


def tally(frame: pd.DataFrame, ind: dict, state: str) -> dict:
    """Plain rules, each one either bullish or bearish, so the count is easy to check."""
    close = float(frame["c"].iloc[-1])
    bull: list[str] = []
    bear: list[str] = []

    def side(cond: bool | None, yes: str, no: str) -> None:
        if cond is None:
            return
        (bull if cond else bear).append(yes if cond else no)

    sma20, sma60 = _val(ind["sma20"]), _val(ind["sma60"])
    dif, dea, rsi = _val(ind["dif"]), _val(ind["dea"]), _val(ind["rsi14"])
    cmf_value = _val(ind["cmf"])
    side(close > sma20 if sma20 else None, f"收盘 {close:.3f} 在 20 均线 {_f(sma20, 3)} 上方", f"收盘 {close:.3f} 在 20 均线 {_f(sma20, 3)} 下方")
    side(close > sma60 if sma60 else None, f"收盘在 60 均线 {_f(sma60, 3)} 上方", f"收盘在 60 均线 {_f(sma60, 3)} 下方")
    side(sma20 > sma60 if sma20 and sma60 else None, "20 均线在 60 均线上方（多头排列）", "20 均线在 60 均线下方（空头排列）")
    side(dif > 0 if dif is not None else None, f"DIF {_f(dif, 3)} 在 0 轴上方", f"DIF {_f(dif, 3)} 在 0 轴下方")
    side(dif > dea if dif is not None and dea is not None else None, f"DIF 高于 DEA {_f(dea, 3)}（MACD 柱为正）", f"DIF 低于 DEA {_f(dea, 3)}（MACD 柱为负）")
    side(rsi >= 50 if rsi is not None else None, f"RSI14 = {_f(rsi, 1)}，在 50 上方", f"RSI14 = {_f(rsi, 1)}，在 50 下方")
    if cmf_value is not None and abs(cmf_value) >= 0.05:
        side(cmf_value > 0, f"CMF = {_f(cmf_value, 3)}，资金流入", f"CMF = {_f(cmf_value, 3)}，资金流出")
    if len(frame) > 21:
        change = close / float(frame["c"].iloc[-21]) - 1
        if abs(change) >= 0.05:
            side(change > 0, f"最近 20 根涨了 {_p(change)}", f"最近 20 根跌了 {_p(change)}")
    if state in ("up", "down"):
        side(state == "up", "走势状态：上涨趋势", "走势状态：下跌趋势")
    warn = []
    if rsi is not None and rsi >= 75:
        warn.append(f"RSI14 = {rsi:.1f}，超买，追高风险大")
    if rsi is not None and rsi <= 25:
        warn.append(f"RSI14 = {rsi:.1f}，超卖，可能反弹")
    return {"bull": bull, "bear": bear, "warn": warn}


def candidate_plans(lab: dict, frame: pd.DataFrame, code: str, costs: dict, lot: int, cash: float,
                    states: list[str]) -> list[dict]:
    ranking = lab.get("ranking") or []
    pool: list[dict] = []

    def add(row: dict | None) -> None:
        if row and row["id"] not in {item["id"] for item in pool} and len(pool) < MAX_PLANS:
            pool.append(row)

    add(lab.get("best"))
    holds = [row for row in ranking if row.get("holds")]
    for row in holds[:3]:
        add(row)
    for kind in ("single", "filter", "backup", "regime"):
        add(next((row for row in holds if row["kind"] == kind), None))
    for row in sorted(holds, key=lambda r: r["test"].get("ret") or 0, reverse=True)[:2]:
        add(row)
    out = []
    for row in pool:
        detail = plan_detail(frame, row["spec"], code, costs, lot, cash, states)
        is_open = detail.get("open")
        last = detail["trades"][-1] if detail["trades"] else None
        if is_open:
            now = f"持有中（{date_str(is_open['entry_ts'])} 买入，买价 {is_open['entry']:.3f}）"
        elif last:
            now = f"空仓（上次 {date_str(last['exit_ts'])} 卖出）"
        else:
            now = "空仓（这段历史没有交易）"
        out.append({
            "id": row["id"], "spec": row["spec"], "label": row["label"], "kind": row["kind"],
            "kind_name": row["kind_name"], "train": row["train"], "test": row["test"],
            "holds": row["holds"], "beats_hold": row["beats_hold"], "open": bool(is_open), "now": now,
        })
    return out


def _benchmark(store, code: str) -> dict | None:
    bench = "US.QQQ" if market_of(code) == "US" else "HK.800000" if market_of(code) == "HK" else None
    if not bench or bench == code:
        return None
    rows = store.candles(bench, "1d")[-300:]
    if len(rows) < 80:
        return None
    frame = pd.DataFrame(rows)
    state = annotate(frame)["states"][-1]
    close = frame["c"].astype(float)
    return {
        "code": bench, "state": state,
        "change_20": float(close.iloc[-1] / close.iloc[-21] - 1),
        "text": f"{bench}：{STATE_NAME.get(state, state)}，最近 20 根 {_p(float(close.iloc[-1] / close.iloc[-21] - 1))}",
    }


def build_context(store, code: str, costs: dict, account: dict, options: dict, lab: dict) -> dict:
    meta = store.stock(code) or {"name": code, "lot_size": 0}
    rows = store.candles(code, "1d")[-600:]
    if len(rows) < 80:
        raise ValueError("这只股票本地日K不到 80 根，无法做投资方案。先勾选监控并等下载完成。")
    frame = pd.DataFrame(rows).reset_index(drop=True)
    ind = compute(frame)
    states = annotate(frame, ind)["states"]
    state = states[-1]
    price = float(frame["c"].iloc[-1])
    atr_value = _val(ind["atr14"])
    lot = lot_of(code, int(meta.get("lot_size") or 0))
    equity = float(account.get("equity") or 0) or 100_000.0
    holding = float(account.get("qty") or 0)
    full = pd.DataFrame(store.candles(code, "1d")[-5000:]).reset_index(drop=True)
    full_states = annotate(full)["states"]
    plans = candidate_plans(lab, full, code, costs, int(meta.get("lot_size") or 0), equity, full_states) if lab and not lab.get("empty") else []
    return {
        "code": code,
        "name": meta.get("name") or code,
        "market": market_of(code),
        "currency": account.get("currency") or ("USD" if market_of(code) == "US" else "HKD"),
        "price": price,
        "date": date_str(frame["ts"].iloc[-1]),
        "state": state,
        "lot": lot,
        "account": {**account, "equity": equity, "equity_assumed": not account.get("equity")},
        "holding": holding,
        "volume": volume_read(frame),
        "volatility": volatility_read(frame, atr_value),
        "tally": tally(frame, ind, state),
        "benchmark": _benchmark(store, code),
        "plans": plans,
        "lab_hold": (lab or {}).get("hold"),
        "options": {key: value for key, value in options.items() if key != "contracts"} | {"contracts": options.get("contracts") or []},
        "structures": build_structures(code, price, atr_value or price * 0.03, equity, lot, holding, options),
        "support": float(frame["l"].iloc[-20:].min()),
        "resistance": float(frame["h"].iloc[-20:].max()),
        "atr": atr_value,
    }


def rule_plan(ctx: dict) -> dict:
    """The deterministic plan, used when no AI is set and as a cross-check."""
    t = ctx["tally"]
    gap = len(t["bull"]) - len(t["bear"])
    state = ctx["state"]
    if state == "up" or gap >= 3:
        direction = "up"
    elif state == "down" or gap <= -3:
        direction = "down"
    elif state in ("range", "squeeze") and abs(gap) <= 2:
        direction = "range"
    else:
        direction = "unclear"
    volume = ctx["volume"]["verdict"]
    plans = ctx["plans"]
    good = [p for p in plans if p["holds"] and (p["test"].get("n") or 0) >= 3]
    good.sort(key=lambda p: p["test"].get("ret") or 0, reverse=True)
    primary = good[0] if good else None
    votes = 0
    if direction == "up":
        votes += 1 if volume in ("放量上涨", "缩量下跌", "量能平稳") else 0
        votes += 1 if primary and primary["open"] else 0
    elif direction == "down":
        votes += 1 if volume in ("放量下跌", "量价背离") else 0
        votes += 1 if primary and not primary["open"] else 0
    confidence = "high" if votes == 2 and abs(gap) >= 4 else "medium" if votes >= 1 else "low"
    held = ctx["holding"] > 0
    ids = {s["id"]: s for s in ctx["structures"]}
    hv_pct = ctx["volatility"]["hv_pct"] or 0.5

    def cheap(sid: str) -> bool:
        item = ids.get(sid)
        return bool(item and item["liquid"] and (item["hedge_cost_annual"] or 0) <= HIGH_HEDGE_COST)

    def first(*choices: str) -> str:
        return next((sid for sid in choices if sid in ids), "cash_wait")

    if direction == "up" and confidence == "high":
        sid = first("stock_only") if hv_pct < 0.7 or held else ("protective_put" if cheap("protective_put") else first("collar", "stock_only"))
    elif direction == "up" and confidence == "medium":
        sid = "protective_put" if cheap("protective_put") else first("collar", "put_spread", "stock_only")
    elif direction == "up":
        sid = first("long_call", "cash_wait")
    elif direction == "range":
        sid = first("covered_call", "cash_wait") if held else "cash_wait"
    elif direction == "down":
        sid = first("protective_put", "reduce_half") if held else "cash_wait"
    else:
        sid = first("collar", "reduce_half") if held else "cash_wait"
    if held and sid == "stock_only":
        sid = "cash_wait"
    level = "none" if sid in ("cash_wait", "reduce_half") else (
        "standard" if direction == "up" and confidence == "high" and primary else "light")
    structure = ids.get(sid) or ids["cash_wait"]
    stop = structure.get("stop") or (ctx["price"] - 2 * (ctx["atr"] or 0))
    return {
        "summary": f"程序规则：{DIRECTIONS[direction]}，把握{CONFIDENCE[confidence]}，建议「{STRUCTURE_NAME[sid]}」。",
        "market_view": {
            "direction": direction, "confidence": confidence, "horizon": "未来 2-6 周",
            "bull_points": t["bull"][:5], "bear_points": t["bear"][:5],
        },
        "volume_view": {"verdict": volume, "detail": ctx["volume"]["lines"][0]},
        "timing": {
            "primary": primary["id"] if primary else "wait",
            "why": (f"后 30% 收益 {_p(primary['test'].get('ret'))}、{primary['test'].get('n')} 笔，现在{primary['now']}"
                    if primary else "没有后段依然赚钱的方案"),
            "alternatives": [{"id": p["id"], "switch_when": "主方案连续两笔亏损，或走势状态改变时"} for p in good[1:3]],
        },
        "structure": {"id": sid, "why": STRUCTURE_FIT[sid], "hedge_logic": _hedge_text(structure)},
        "position": {"level": level, "why": f"方向{DIRECTIONS[direction]}、把握{CONFIDENCE[confidence]}"},
        "execution": {
            "entry": ("现在不买。等方向变清楚、买卖规则给出买入信号再考虑" if sid == "cash_wait"
                      else "按择时方案的下一个买入信号进场" if primary else "等出现明确信号"),
            "stop": f"{stop:.3f}（约 2 倍 ATR）",
            "take_profit": f"先看 20 根高点 {ctx['resistance']:.3f}",
            "invalidation": [f"收盘跌破 20 根低点 {ctx['support']:.3f}"],
        },
        "if_holding": "按止损价保护；跌破止损先减仓。" if held else "（目前没有持仓）",
        "risks": ["回测结果不代表未来", "期权有时间价值损耗，到期前不动也会亏一部分权利金"],
    }


def _hedge_text(structure: dict) -> str:
    if not structure.get("hedge_cost_pct"):
        return "不用期权对冲，靠止损控制风险。" if structure["id"] == "stock_only" else ""
    pct = structure["hedge_cost_pct"]
    text = f"期权净{'支出' if pct > 0 else '收入'}占仓位 {abs(pct) * 100:.2f}%"
    if structure.get("hedge_cost_annual"):
        text += f"（年化 {abs(structure['hedge_cost_annual']) * 100:.1f}%）"
    if structure.get("floor"):
        text += f"，到期前最低卖在 {structure['floor']:g}"
    if structure.get("cap"):
        text += f"，涨过 {structure['cap']:g} 的部分让出去"
    return text + "。"


SYSTEM = """你是一名理性、谨慎的投资分析师，在用户自己电脑上的看盘软件里工作。用户会参考你的方案做模拟交易或自己决定，所以你要像对自己的钱负责一样。

硬性规则（违反任何一条都算错）：
1. 只使用【资料】里给出的数字。资料里没有的信息（财报、新闻、宏观）写“资料里没有”，不要编。
2. 择时方案只能从【择时方案】表里原样抄写 ID（或写 wait）；仓位结构只能从【仓位结构】表里原样抄写 ID。不能自己发明合约、行权价、股数或金额。
3. 回测是过去这段历史的结果，不保证未来。不得使用“一定”“必涨”“稳赚”“保证”“无风险”。
4. 先保本，再求收益：证据矛盾或把握低时选观望或轻仓；下跌趋势里不新开多仓。
5. 对冲要讲成本：期权保护是要花钱的，写出对冲成本占仓位的百分比和年化成本；年化成本高于 15% 时，优先考虑领口或价差保护，而不是单买认沽。
6. 只输出一个 JSON 对象。不要输出 JSON 以外的任何文字，不要用 ``` 包起来。所有说明用简体中文短句，每条理由都要带上依据的数字。"""

RULES = """【决策规则】（按顺序套用，写理由时说明你套用了哪一条）
A. 方向 direction：
   - up：走势状态是上涨趋势，或者偏多信号比偏空信号多 3 个以上。
   - down：走势状态是下跌趋势，或者偏空信号比偏多信号多 3 个以上。
   - range：走势状态是震荡或收口，且多空信号相差不超过 2 个。
   - unclear：其他情况；或者最近 5 根K线内出现了和方向相反的重要转折（背离、1-2-3 转折、跌破前低）。
B. 把握 confidence：看“方向、成交量、择时方案现在是否持有”三件事——三件一致 = high，两件一致 = medium，其余 = low。
   成交量支持上涨的情况：放量上涨、缩量回调；支持下跌：放量下跌、量价顶背离。
C. 择时方案 timing.primary：只考虑「后段有效 = 是」的方案；优先「后30%收益」高、「后30%笔数」≥ 3、回撤小的。方向是 down 或 unclear 且没有方案在持有时，写 wait。
   alternatives 写 1 到 2 个备选，并说明“出现什么情况就切换到它”（例如走势从趋势变成震荡、主方案连续亏损）。
D. 仓位结构 structure.id：
   - up + high：波动率百分位 < 70% → stock_only；≥ 70% → protective_put（对冲年化成本 > 15% 时改用 collar）。
   - up + medium：protective_put；年化成本 > 15% → collar 或 put_spread。
   - up + low：long_call（最多亏权利金）或 cash_wait。
   - range：已持有 → covered_call；未持有 → cash_wait。
   - down：已持有 → protective_put 或 reduce_half；未持有 → cash_wait。
   - unclear：已持有 → collar；未持有 → cash_wait。
   - 只能选【仓位结构】表里出现的 ID（没有期权时只能选 stock_only、reduce_half、cash_wait）。流动性为“差”的结构尽量不选；选了必须在 risks 里说明。
E. 仓位 position.level：up + high 且主择时方案后段有效 → standard；up + medium → standard 或 light；其他 → light；结构是 cash_wait 或 reduce_half 时必须是 none。
F. 止损和目标只用资料里的数字：ATR、20 根高低点、结构表里的保护价和封顶价。"""

STEPS = """【思考步骤】（在心里完成，只输出最终 JSON）
1. 数【多空信号统计】里偏多和偏空各几个，结合【走势状态】和【最近转折点】，按规则 A 定方向。
2. 读【成交量】，判断量能是否配合方向。
3. 读【择时方案】，看哪些后段依然有效、现在是持有还是空仓，按规则 C 选主方案和备选。
4. 按规则 B 定把握。
5. 读【波动率】和【仓位结构】的对冲成本、情景盈亏，按规则 D 选结构，并用情景表说明“跌 10%/20% 时亏多少、涨 10% 时赚多少”。
6. 按规则 E 定仓位，按规则 F 写执行计划。
7. 写出判断错误的信号和主要风险。"""

SCHEMA = """【输出格式】只输出下面这个 JSON（键名不能改，值换成你的内容）：
{
  "summary": "一句话结论，不超过 60 字",
  "market_view": {
    "direction": "up | down | range | unclear 选一个",
    "confidence": "high | medium | low 选一个",
    "horizon": "适用的时间范围，例如：未来 2-6 周",
    "bull_points": ["偏多证据，每条带数字"],
    "bear_points": ["偏空证据，每条带数字"]
  },
  "volume_view": {"verdict": "放量上涨 | 缩量上涨 | 放量下跌 | 缩量下跌 | 量价背离 | 量能平稳 选一个", "detail": "一两句，带数字"},
  "timing": {
    "primary": "择时方案表里的 ID，或 wait",
    "why": "为什么选它（带后30%收益、笔数、现在是否持有）",
    "alternatives": [{"id": "择时方案表里的另一个 ID", "switch_when": "出现什么情况就切换到它"}]
  },
  "structure": {
    "id": "仓位结构表里的 ID",
    "why": "为什么这样配置（套用了规则 D 的哪一条）",
    "hedge_logic": "对冲保护了什么、花了多少（成本占比和年化）、放弃了什么（封顶价）；不对冲就说明为什么不需要"
  },
  "position": {"level": "standard | light | none 选一个", "why": "原因"},
  "execution": {
    "entry": "怎么进场：价位或条件",
    "stop": "止损价或条件（用资料里的数字）",
    "take_profit": "目标价或分批止盈条件",
    "invalidation": ["出现什么情况说明判断错了"]
  },
  "if_holding": "如果已经持有这只股票，现在该怎么做",
  "risks": ["主要风险，1 到 3 条"]
}"""


def _structure_rows(ctx: dict) -> list[str]:
    cur = ctx["currency"]
    lines = ["ID | 名称 | 适合 | 股数口径 | 每条腿 | 期权净支出 | 对冲成本占仓位 | 年化成本 | 保护价 | 封顶价 | 盈亏平衡 | 最大亏损 | 流动性"]
    for s in ctx["structures"]:
        legs = "；".join(leg["text"] + f" @ {leg['price']:.3f}" for leg in (s["legs"] or s.get("sell_legs") or [])) or "无"
        floor = _f(s.get("floor"), 2) if s.get("floor") else "无"
        if s.get("floor_until"):
            floor += f"（只保护到 {s['floor_until']:g}）"
        lines.append(
            f"{s['id']} | {s['name']} | {s['fits']} | {s['basis']} | {legs} | {_f(s['premium'])} {cur} | "
            f"{_p(s['hedge_cost_pct'], 2) if s['hedge_cost_pct'] else '无'} | {_p(s['hedge_cost_annual']) if s['hedge_cost_annual'] else '无'} | "
            f"{floor} | {_f(s.get('cap'), 2) if s.get('cap') else '不封顶'} | {_f(s.get('breakeven'), 3) if s.get('breakeven') else '无'} | "
            f"{_f(s.get('max_loss')) + ' ' + cur if s.get('max_loss') is not None else '见情景表'} | {'好' if s['liquid'] else '差'}"
        )
    lines.append("")
    lines.append(f"【到期情景盈亏】（股价到期时变动多少 → 整个结构赚亏多少 {cur}；期权按到期内在价值计算，不含手续费）")
    moves = [m["move"] for m in ctx["structures"][0]["scenarios"]]
    lines.append("ID | " + " | ".join(f"{m * 100:+.0f}%" for m in moves))
    for s in ctx["structures"]:
        lines.append(s["id"] + " | " + " | ".join(f"{m['pnl']:,.0f}" for m in s["scenarios"]))
    return lines


def build_plan_prompt(store, code: str, ctx: dict) -> dict:
    base = build_prompt(store, code, "1d", choices=False)
    cur = ctx["currency"]
    acct = ctx["account"]
    lines = [base.get("data", "")]
    lines += ["", "【账户与持仓】"]
    lines.append(f"账户：{acct.get('label') or '未连接（按 100,000 估算）'}；总资产约 {_f(acct['equity'], 0)} {cur}"
                 + ("（没读到账户，按 100,000 估算）" if acct.get("equity_assumed") else ""))
    if ctx["holding"]:
        lines.append(f"已持有这只股票 {ctx['holding']:g} 股，成本 {_f(acct.get('cost'), 3)}，浮动盈亏 {_f(acct.get('pl'))} {cur}")
    else:
        lines.append("目前没有持有这只股票")
    if acct.get("option_positions"):
        lines.append("已持有相关期权：" + "；".join(acct["option_positions"]))
    lines.append(f"每手 {ctx['lot']} 股。标准仓位 = 用总资产的 1% 承担风险（止损距离 2 倍 ATR），且单只股票不超过总资产 20%。轻仓 = 标准仓位的一半。")
    lines += ["", "【多空信号统计】"]
    t = ctx["tally"]
    lines.append(f"偏多 {len(t['bull'])} 个：" + ("；".join(t["bull"]) or "无"))
    lines.append(f"偏空 {len(t['bear'])} 个：" + ("；".join(t["bear"]) or "无"))
    if t["warn"]:
        lines.append("注意：" + "；".join(t["warn"]))
    lines += ["", "【成交量】"] + ctx["volume"]["lines"]
    lines += ["", "【波动率】"] + ctx["volatility"]["lines"]
    lines.append(f"20 根低点（支撑参考）{ctx['support']:.3f}，20 根高点（压力参考）{ctx['resistance']:.3f}")
    if ctx["benchmark"]:
        lines += ["", "【大盘】", ctx["benchmark"]["text"]]
    lines += ["", "【择时方案】（程序用全部历史回测：前 70% 选出、后 30% 检验；“现在”= 按这个方案此刻是持有还是空仓）"]
    hold = ctx.get("lab_hold") or {}
    if hold.get("test") is not None:
        lines.append(f"对比：后 30% 直接买入持有 {_p(hold['test'])}")
    lines.append("ID | 方案 | 类型 | 前70%收益 | 后30%收益 | 后30%笔数 | 后30%胜率 | 后30%最大回撤 | 后段有效 | 跑赢持有 | 现在")
    for p in ctx["plans"]:
        test = p["test"]
        lines.append(
            f"{p['id']} | {p['label']} | {p['kind_name']} | {_p(p['train'].get('ret'))} | {_p(test.get('ret'))} | {test.get('n')} | "
            f"{_f((test.get('win_rate') or 0) * 100, 0)}% | {_f((test.get('max_dd') or 0) * 100, 1)}% | "
            f"{'是' if p['holds'] else '否'} | {'是' if p['beats_hold'] else '否'} | {p['now']}"
        )
    if not ctx["plans"]:
        lines.append("没有可用的方案（K线太少）")
    lines.append("wait | 观望，等更清楚的信号")
    lines += ["", "【期权】"]
    opts = ctx["options"]
    if opts.get("ok"):
        lines.append("候选合约（IV = 隐含波动率；未平仓量越大、价差越小越好成交）：")
        lines.append("合约 | 类型 | 行权价 | 到期 | 剩余天数 | 买价 | 卖价 | IV | Delta | 未平仓 | 价差 | 流动性")
        for c in opts["contracts"]:
            lines.append(
                f"{c['code']} | {'认购' if c['type'] == 'CALL' else '认沽'} | {c['strike']:g} | {c['expiry']} | {c['days']} | "
                f"{c['bid']:.3f} | {c['ask']:.3f} | {_f((c['iv'] or 0) * 100, 1)}% | {_f(c['delta'], 2)} | {c['open_interest']} | "
                f"{_f((c['spread_pct'] or 0) * 100, 1)}% | {'好' if c['liquid'] else '差'}"
            )
    else:
        lines.append(f"没有可用的期权：{opts.get('note') or '无'}。只能选 stock_only、reduce_half 或 cash_wait。")
    lines += ["", "【仓位结构】（程序已按真实报价算好；你只能选 ID）"] + _structure_rows(ctx)
    data = "\n".join(lines)
    user = "【资料】\n" + data + "\n\n" + RULES + "\n\n" + STEPS + "\n\n" + SCHEMA
    return {"system": SYSTEM, "user": user, "full": SYSTEM + "\n\n" + user}


def _extract_json(text: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.MULTILINE).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("AI 没有返回 JSON")
    return json.loads(cleaned[start:end + 1])


def _texts(value, limit: int = 6) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()][:limit]


def parse_plan(text: str, ctx: dict, fallback: dict) -> tuple[dict, list[str]]:
    """Validate the AI's JSON against the lists the program offered."""
    data = _extract_json(text)
    issues: list[str] = []
    mv = data.get("market_view") or {}
    direction = str(mv.get("direction") or "").strip().lower()
    if direction not in DIRECTIONS:
        issues.append(f"方向「{direction or '空'}」无效，已改用程序的判断")
        direction = fallback["market_view"]["direction"]
    confidence = str(mv.get("confidence") or "").strip().lower()
    if confidence not in CONFIDENCE:
        confidence = "low"
    plan_ids = {p["id"] for p in ctx["plans"]}
    timing = data.get("timing") or {}
    primary = str(timing.get("primary") or "").strip()
    if primary != "wait" and primary not in plan_ids:
        issues.append(f"择时方案「{primary or '空'}」不在列表里，已改用程序的选择")
        primary = fallback["timing"]["primary"]
    alternatives = []
    for item in timing.get("alternatives") or []:
        if isinstance(item, dict) and item.get("id") in plan_ids and item.get("id") != primary:
            alternatives.append({"id": item["id"], "switch_when": str(item.get("switch_when") or "")})
    structure = data.get("structure") or {}
    sid = str(structure.get("id") or "").strip()
    structure_ids = {s["id"] for s in ctx["structures"]}
    if sid not in structure_ids:
        issues.append(f"仓位结构「{sid or '空'}」不在列表里，已改用程序的选择")
        sid = fallback["structure"]["id"]
    if ctx["holding"] <= 0 and direction == "down" and sid not in ("cash_wait",):
        issues.append("下跌趋势里不新开多仓，已改为观望")
        sid = "cash_wait"
    level = str((data.get("position") or {}).get("level") or "").strip().lower()
    if level not in LEVELS:
        level = "light"
    if sid in ("cash_wait", "reduce_half"):
        level = "none"
    execution = data.get("execution") or {}
    volume = data.get("volume_view") or {}
    verdict = str(volume.get("verdict") or "").strip()
    plan = {
        "summary": str(data.get("summary") or "").strip()[:200],
        "market_view": {
            "direction": direction, "confidence": confidence,
            "horizon": str(mv.get("horizon") or ""),
            "bull_points": _texts(mv.get("bull_points")), "bear_points": _texts(mv.get("bear_points")),
        },
        "volume_view": {"verdict": verdict if verdict in VOLUME_VERDICTS else ctx["volume"]["verdict"],
                        "detail": str(volume.get("detail") or "")},
        "timing": {"primary": primary, "why": str(timing.get("why") or ""), "alternatives": alternatives[:3]},
        "structure": {"id": sid, "why": str(structure.get("why") or ""), "hedge_logic": str(structure.get("hedge_logic") or "")},
        "position": {"level": level, "why": str((data.get("position") or {}).get("why") or "")},
        "execution": {
            "entry": str(execution.get("entry") or ""), "stop": str(execution.get("stop") or ""),
            "take_profit": str(execution.get("take_profit") or ""),
            "invalidation": _texts(execution.get("invalidation")),
        },
        "if_holding": str(data.get("if_holding") or ""),
        "risks": _texts(data.get("risks"), 4),
    }
    banned = re.compile(r"一定|必涨|稳赚|保证|无风险")
    if banned.search(json.dumps(plan, ensure_ascii=False)):
        issues.append("AI 的措辞里有“一定/保证”之类的绝对说法，请当作参考，不要当真")
    return plan, issues


def agreement(plan: dict, rule: dict) -> dict:
    return {
        "direction": plan["market_view"]["direction"] == rule["market_view"]["direction"],
        "structure": plan["structure"]["id"] == rule["structure"]["id"],
        "timing": plan["timing"]["primary"] == rule["timing"]["primary"],
    }


def public_context(ctx: dict) -> dict:
    return {key: value for key, value in ctx.items()} | {"disclaimer": DISCLAIMER}

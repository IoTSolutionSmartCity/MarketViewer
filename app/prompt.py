"""The full AI prompt. Every number arrives with its meaning and the answer
format is fixed, so a small model can follow it step by step.
"""

from __future__ import annotations

import re

import pandas as pd

from .backtest import DISCLAIMER
from .indicators import compute
from .states import STATE_NAME, annotate
from .strategies import BY_ID, STRATEGIES
from .util import date_str

SYSTEM_PROMPT = """你是一名谨慎的股票技术分析助手，运行在用户自己电脑上的看盘软件里。

你必须遵守：
1. 只使用【资料】里给出的数字。资料里没有的，写“资料里没有”，不要编。
2. 回测和适配表是“过去这段历史”的结果，不代表以后。不要承诺收益，不要用“一定”“肯定”“稳赚”。
3. 不要催促用户买卖。你给的是“现在更像哪种行情、哪种策略更贴”，最终由用户决定。
4. 推荐策略时，只能从【可选策略】里选一个 ID 原样抄写；如果证据不够，写 wait。
5. 用简体中文，句子短。每一条结论后面用括号写出依据的数字。
6. 严格按【输出格式】输出，标题一个字都不要改，也不要加别的标题。"""

STEPS = """【请按这个顺序思考，但只输出最后的格式】
第 1 步：看【走势状态】。现在是上涨趋势、下跌趋势、震荡、收口还是不明？最近一次变化是哪天？
第 2 步：看【指标快照】。每个指标后面已经写了“含义”，数一数偏多和偏空的各有几个。
第 3 步：看【最近转折点】。最近 10 根K线里有没有背离、1-2-3 转折、跌破前低或升破前高？
第 4 步：看【策略适配表】。只看“成交笔数 ≥ 5”的行；在“当前状态”那一列里，期望值最高的是哪个策略？如果都是“样本少”，要说清楚。
第 5 步：看【实验室结论】（如果有）。前段选出、后段依然有效的方案是哪一个？
第 6 步：把第 1 到第 5 步合起来，选出一个最适合现在的策略 ID；证据互相矛盾时写 wait。
第 7 步：写出什么情况说明你错了（失效条件），以及接下来要盯的价位。"""

OUTPUT_FORMAT = """【输出格式】（照抄标题）
【一句话结论】
（不超过 40 字）
【现在的行情】
（上涨趋势/下跌趋势/震荡/收口/不明，加 1 句依据）
【证据】
1. ……（数字）
2. ……（数字）
3. ……（数字）
【策略判断】
推荐策略ID：（从可选策略里原样抄一个 ID，或者 wait）
理由：……
【失效条件】
（出现什么情况就说明判断错了）
【要盯的价位】
支撑：……  压力：……  止损参考：……
【风险提示】
（1 到 2 句。必须包含：这是历史数据的分析，不是对未来的保证）"""


def _fmt(value, digits: int = 2) -> str:
    if value is None or (isinstance(value, float) and value != value):
        return "无"
    return f"{float(value):.{digits}f}"


def _meaning(name: str, value: float | None, close: float, ind: dict, i: int) -> str:
    if value is None:
        return "数据不足"
    if name.startswith("sma") or name.startswith("ema"):
        return "收盘在线上方，偏多" if close > value else "收盘在线下方，偏空"
    if name.startswith("rsi"):
        if value >= 70:
            return "超买区（大于 70），涨得很急"
        if value <= 30:
            return "超卖区（小于 30），跌得很急"
        return "偏强（50-70）" if value >= 50 else "偏弱（30-50）"
    if name == "dif":
        dea = ind["dea"].iloc[i]
        side = "在 0 轴上方，中期偏多" if value > 0 else "在 0 轴下方，中期偏空"
        cross = "，且高于 DEA（短期动能向上）" if dea == dea and value > dea else "，且低于 DEA（短期动能向下）"
        return side + cross
    if name == "adx":
        if value > 25:
            return "大于 25，有明显趋势"
        if value < 20:
            return "小于 20，没有趋势，偏震荡"
        return "20-25 之间，趋势不明显"
    if name == "k":
        if value > 80:
            return "高于 80，高位"
        if value < 20:
            return "低于 20，低位"
        return "中间区域"
    if name == "boll_b":
        if value > 1:
            return "收盘在布林上轨之外，很强或过热"
        if value < 0:
            return "收盘在布林下轨之外，很弱或超跌"
        return f"在布林带内，位置 {value * 100:.0f}%（0 是下轨，100 是上轨）"
    if name == "cmf":
        if value > 0.1:
            return "大于 0.1，资金流入"
        if value < -0.1:
            return "小于 -0.1，资金流出"
        return "接近 0，资金中性"
    if name == "vol_ratio":
        if value > 1.5:
            return "大于 1.5，明显放量"
        if value < 0.7:
            return "小于 0.7，明显缩量"
        return "量能正常"
    if name == "atr14":
        return f"平均每根K线波动 {value / close * 100:.2f}%（用来定止损距离）"
    if name == "bias24":
        return "偏离 24 根均线 " + ("较多，有回归压力" if abs(value) > 8 else "不大")
    return ""


SNAPSHOT = [
    ("sma20", "20 根均线"), ("sma60", "60 根均线"), ("sma250", "250 根均线（约一年）"),
    ("rsi14", "RSI14"), ("dif", "MACD 的 DIF"), ("adx", "ADX 趋势强度"),
    ("k", "KDJ 的 K"), ("boll_b", "布林 %B"), ("cmf", "CMF 资金流"),
    ("vol_ratio", "量比"), ("atr14", "ATR14 波动"), ("bias24", "BIAS24 乖离"),
]


def build_prompt(store, code: str, k: str = "1d", lab: dict | None = None,
                 anchors: list[dict] | None = None, choices: bool = True) -> dict:
    meta = store.stock(code) or {"name": code}
    rows = store.candles(code, k)[-600:]
    allowed = [item.id for item in STRATEGIES]
    if len(rows) < 30:
        return {"ok": False, "error": "本地K线不到 30 根，无法生成提示词。", "allowed": allowed}
    frame = pd.DataFrame(rows).reset_index(drop=True)
    ind = compute(frame)
    noted = annotate(frame, ind)
    i = len(frame) - 1
    close = float(frame["c"].iloc[i])
    states = noted["states"]
    state = states[i]
    last_change = None
    for j in range(i, 0, -1):
        if states[j] != states[j - 1]:
            last_change = j
            break
    recent = states[-60:]
    share = {key: recent.count(key) / len(recent) for key in ("up", "down", "range", "squeeze", "neutral")}

    lines = [f"股票：{code} {meta.get('name') or ''}", f"K线周期：{k}"]
    total = (store.bounds(code, k).get("n") or len(frame)) if k in ("1m", "1d") else len(frame)
    lines.append(
        f"本次计算用的K线：{date_str(frame['ts'].iloc[0])} 到 {date_str(frame['ts'].iloc[i])}，共 {len(frame)} 根"
        f"（本地一共 {total} 根，只取最近 600 根）"
    )
    lines.append(f"最新收盘：{_fmt(close, 3)}")
    window = frame.iloc[-20:]
    change_20 = close / float(window["c"].iloc[0]) - 1 if len(window) > 1 else 0
    lines.append(
        f"最近 20 根：最高 {_fmt(window['h'].max(), 3)}，最低 {_fmt(window['l'].min(), 3)}，涨跌 {change_20 * 100:.2f}%"
    )
    lines.append("")
    lines.append("【最近 10 根K线】日期 | 开 | 高 | 低 | 收 | 成交量")
    for _, row in frame.iloc[-10:].iterrows():
        lines.append(
            f"{date_str(row['ts'])} | {_fmt(row['o'], 3)} | {_fmt(row['h'], 3)} | {_fmt(row['l'], 3)} | {_fmt(row['c'], 3)} | {int(row['v'] or 0)}"
        )
    lines.append("")
    lines.append("【走势状态】（规则：ADX>25 且价格在 20、60 均线同侧且高低点同向 = 趋势；ADX<20 = 震荡；布林带宽在近半年最低 20% = 收口）")
    lines.append(f"现在：{STATE_NAME.get(state, state)}")
    if last_change is not None:
        lines.append(
            f"最近一次变化：{date_str(frame['ts'].iloc[last_change])}，从「{STATE_NAME.get(states[last_change - 1])}」变为「{STATE_NAME.get(states[last_change])}」"
        )
    lines.append(
        "最近 60 根的构成：" + "，".join(f"{STATE_NAME[key]} {share[key] * 100:.0f}%" for key in share)
    )
    lines.append("")
    lines.append("【指标快照】名称 = 数值 → 含义")
    for name, label in SNAPSHOT:
        raw = ind[name].iloc[i]
        value = None if raw != raw else float(raw)
        lines.append(f"{label} = {_fmt(value, 3)} → {_meaning(name, value, close, ind, i)}")
    lines.append("")
    lines.append("【最近转折点】（最多 8 个，越下面越新）")
    turns = noted["turns"][-8:]
    if not turns:
        lines.append("没有")
    for turn in turns:
        lines.append(f"{date_str(turn['ts'])}：{turn['text']}（距今 {i - turn['index']} 根）")
    lines.append("")
    lines.append("【策略适配表】（只用后 30% 样本判断；期望值 = 平均每笔收益；成交少于 30 笔标“样本少”）")
    lines.append("策略ID | 名称 | 状态 | 成交笔数 | 胜率 | 期望值 | 样本少")
    fit = [row for row in store.fit(code, k) if row["state"] in ("ALL", state)]
    if not fit:
        lines.append("还没有计算（请先打开个股页让程序算一次）")
    for row in fit:
        name = BY_ID[row["strategy"]].name if row["strategy"] in BY_ID else row["strategy"]
        win = "无" if row.get("win_rate") is None else f"{row['win_rate'] * 100:.0f}%"
        exp = "无" if row.get("expectancy") is None else f"{row['expectancy'] * 100:.2f}%"
        state_name = "全部" if row["state"] == "ALL" else f"当前状态（{STATE_NAME.get(row['state'])}）"
        lines.append(
            f"{row['strategy']} | {name} | {state_name} | {row.get('n_trades')} | {win} | {exp} | {'是' if row.get('too_few') else '否'}"
        )
    if lab:
        lines.append("")
        lines.append("【实验室结论】（所有方案在前 70% 排名，在后 30% 检验）")
        for text in lab.get("patterns", [])[:8]:
            lines.append("- " + text)
        best = lab.get("best")
        if best:
            ret = best["test"].get("ret")
            lines.append(f"- 当前排名第一且后段有效的方案：{best['label']}（后 30% 收益 {_fmt((ret or 0) * 100)}%）")
    if anchors:
        lines.append("")
        lines.append("【已经在跟踪的锚点】")
        for anchor in anchors[:5]:
            perf = anchor.get("perf") or {}
            lines.append(
                f"- {anchor.get('label')}，从 {date_str(anchor['start_ts'])} 开始，到现在 {_fmt((perf.get('ret') or 0) * 100)}%"
            )
    if choices:
        lines.append("")
        lines.append("【可选策略】（推荐时只能原样抄写 ID）")
        for item in STRATEGIES:
            lines.append(f"{item.id}：{item.name}（{item.group}）——{item.summary}")
        lines.append("wait：证据不够或互相矛盾，先观望")
    data = "\n".join(lines)
    user = "【资料】\n" + data + "\n\n" + STEPS + "\n\n" + OUTPUT_FORMAT
    return {
        "ok": True,
        "system": SYSTEM_PROMPT,
        "user": user,
        "full": SYSTEM_PROMPT + "\n\n" + user,
        "allowed": allowed,
        "state": state,
        "data": data,
    }


def parse_strategy(text: str, allowed: list[str]) -> str | None:
    match = re.search(r"推荐策略\s*ID\s*[:：]\s*`?([a-z_]+)`?", text or "", re.IGNORECASE)
    if match:
        value = match.group(1).strip().lower()
        if value in allowed:
            return value
        if value == "wait":
            return "wait"
    for sid in allowed:
        if re.search(rf"\b{re.escape(sid)}\b", text or ""):
            return sid
    return None


def rule_pick(store, code: str, k: str, state: str) -> dict:
    """The local fallback when no AI is set: best trusted fit in the current state."""
    fit = store.fit(code, k)
    pool = [row for row in fit if row["state"] == state and (row.get("n_trades") or 0) >= 5]
    if not pool:
        pool = [row for row in fit if row["state"] == "ALL" and (row.get("n_trades") or 0) >= 3]
    pool = [row for row in pool if row.get("expectancy") is not None and row["expectancy"] > 0]
    if not pool:
        return {"strategy": "wait", "reason": "适配表里没有成交够多且期望为正的策略，先观望。"}
    pool.sort(key=lambda row: (0 if row.get("too_few") else 1, row["expectancy"]), reverse=True)
    row = pool[0]
    name = BY_ID[row["strategy"]].name
    return {
        "strategy": row["strategy"],
        "reason": f"当前「{STATE_NAME.get(state, state)}」里，{name} 的期望值最高（每笔 {row['expectancy'] * 100:.2f}%，{row['n_trades']} 笔）。",
    }


DISCLAIMER_TEXT = DISCLAIMER

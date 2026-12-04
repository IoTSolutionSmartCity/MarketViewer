"""A plan is one strategy, or a combination of strategies, written as a dict.

    {"entry": "macd_zero"}                                single strategy
    {"entry": "macd_zero", "filter": "ma200"}             buy only when the filter holds
    {"entry": "turtle", "exit": "rsi_revert"}             A buys; A or B, whichever is first, sells
    {"regime": {"trend": "turtle", "range": "boll_revert"}}  trend states use one, the rest use the other

Every piece only looks at the current candle and earlier ones.
"""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd

from .indicators import adx as adx_fn
from .indicators import sma
from .states import annotate, settled_states
from .strategies import BY_ID

FILTERS = {
    "ma200": {
        "name": "收盘在 200 根均线上方",
        "short": "200均线上方",
        "why": "长线趋势向上时才做多，避开长期下跌的股票。",
    },
    "ma60": {
        "name": "收盘在 60 根均线上方",
        "short": "60均线上方",
        "why": "中期趋势向上时才做多。",
    },
    "vol20": {
        "name": "成交量高于 20 根均量",
        "short": "放量",
        "why": "有资金参与的信号才做，缩量的信号容易是假动作。",
    },
    "adx25": {
        "name": "ADX 高于 25",
        "short": "ADX>25",
        "why": "只在有明显趋势时出手。",
    },
}

TREND_GROUP = ("ma_cross", "macd_zero", "turtle", "adx_trend", "boll_squeeze", "cross_group")
RANGE_GROUP = ("boll_revert", "rsi_revert", "kdj_volume")


def spec_key(spec: dict) -> str:
    return json.dumps(spec, sort_keys=True, ensure_ascii=False)


MAP_STATES = ("up", "down", "range", "squeeze", "neutral")
_BY_PLAN: dict[str, dict] = {}


SHORT = "short:"


def plan_spec(pid: str) -> dict | None:
    """The fixed plan behind an id from all_specs(). A `short:` id is the same plan used on the mirrored chart."""
    if not _BY_PLAN:
        _BY_PLAN.update({spec_id(spec): spec for spec in all_specs()})
    return _BY_PLAN.get(pid.removeprefix(SHORT))


def mirrored(frame: pd.DataFrame) -> pd.DataFrame:
    """Prices turned upside down, so a rule that buys strength here sells weakness on the real chart."""
    scale = float(frame["c"].iloc[0]) ** 2
    out = frame.copy()
    out["o"] = scale / frame["o"].astype(float)
    out["h"] = scale / frame["l"].astype(float)
    out["l"] = scale / frame["h"].astype(float)
    out["c"] = scale / frame["c"].astype(float)
    return out


def holding_after(signal) -> np.ndarray:
    """1 while the last order was a buy, 0 after a sell. Item i is the holding after bar i's signal."""
    sig = np.asarray(signal, dtype=float)
    marks = pd.Series(np.where(sig == 1, 1.0, np.where(sig == -1, 0.0, np.nan)))
    return marks.ffill().fillna(0.0).to_numpy()


def spec_id(spec: dict) -> str:
    if spec.get("map"):
        return "map:" + hashlib.md5(spec_key(spec).encode()).hexdigest()[:10]
    if spec.get("regime"):
        return f"regime:{spec['regime']['trend']}|{spec['regime']['range']}"
    parts = [spec["entry"]]
    if spec.get("exit"):
        parts.append(f"exit:{spec['exit']}")
    if spec.get("filter"):
        parts.append(f"f:{spec['filter']}")
    return "+".join(parts)


def spec_kind(spec: dict) -> str:
    if spec.get("map"):
        return "map"
    if spec.get("regime"):
        return "regime"
    if spec.get("exit"):
        return "backup"
    if spec.get("filter"):
        return "filter"
    return "single"


KIND_NAME = {
    "single": "单一策略",
    "filter": "策略 + 过滤",
    "backup": "A 进场，B 兜底",
    "regime": "按走势切换",
    "map": "按走势换挡",
}


def _name(sid: str) -> str:
    strategy = BY_ID.get(sid)
    return strategy.name if strategy else sid


def spec_label(spec: dict) -> str:
    if spec.get("map"):
        used = {pid for state, pid in spec["map"].items() if pid != "cash" and state != "neutral"}
        shorts = "，含做空" if any(pid.startswith(SHORT) for pid in used) else ""
        return f"按走势换挡（{len(used)} 套组合轮换{shorts}）"
    if spec.get("regime"):
        return f"趋势期用「{_name(spec['regime']['trend'])}」，其余时间用「{_name(spec['regime']['range'])}」"
    text = f"「{_name(spec['entry'])}」"
    if spec.get("exit"):
        text += f" 进场，「{_name(spec['exit'])}」兜底离场"
    if spec.get("filter"):
        text += f"，只在{FILTERS[spec['filter']]['short']}时买"
    return text


def validate(spec) -> dict:
    if isinstance(spec, str):
        if spec in BY_ID:
            return {"entry": spec}
        spec = json.loads(spec)
    if not isinstance(spec, dict):
        raise ValueError("方案格式不对")
    if spec.get("map"):
        table = {}
        for state in MAP_STATES:
            pid = str(spec["map"].get(state) or "cash")
            if pid != "cash" and plan_spec(pid) is None:
                raise ValueError("换挡表里有不认识的组合")
            table[state] = pid
        return {"map": table, "confirm": max(1, min(10, int(spec.get("confirm") or 3)))}
    if spec.get("regime"):
        regime = spec["regime"]
        if regime.get("trend") not in BY_ID or regime.get("range") not in BY_ID:
            raise ValueError("切换方案里有不认识的策略")
        return {"regime": {"trend": regime["trend"], "range": regime["range"]}}
    if spec.get("entry") not in BY_ID:
        raise ValueError("方案里没有进场策略")
    clean = {"entry": spec["entry"]}
    if spec.get("exit"):
        if spec["exit"] not in BY_ID:
            raise ValueError("兜底策略不认识")
        clean["exit"] = spec["exit"]
    if spec.get("filter"):
        if spec["filter"] not in FILTERS:
            raise ValueError("过滤条件不认识")
        clean["filter"] = spec["filter"]
    return clean


def filter_series(df: pd.DataFrame, fid: str) -> pd.Series:
    close = df["c"].astype(float)
    if fid == "ma200":
        return (close > sma(close, 200)).fillna(False)
    if fid == "ma60":
        return (close > sma(close, 60)).fillna(False)
    if fid == "vol20":
        volume = df["v"].astype(float)
        return (volume > volume.rolling(20).mean()).fillna(False)
    if fid == "adx25":
        _p, _m, line = adx_fn(df["h"].astype(float), df["l"].astype(float), close, 14)
        return (line > 25).fillna(False)
    raise ValueError(f"unknown filter {fid}")


class SignalBook:
    """Caches each strategy signal and filter so many plans can share them."""

    def __init__(self, df: pd.DataFrame, states: list[str] | None = None, params: dict | None = None):
        self.df = df.reset_index(drop=True)
        self._states = states
        self.params = params or {}
        self._signals: dict[str, np.ndarray] = {}
        self._filters: dict[str, np.ndarray] = {}

    @property
    def states(self) -> list[str]:
        if self._states is None:
            self._states = annotate(self.df)["states"]
        return self._states

    def signal(self, sid: str) -> np.ndarray:
        if sid not in self._signals:
            raw = BY_ID[sid].signal(self.df, self.params.get(sid))
            self._signals[sid] = np.asarray(raw, dtype=int)
        return self._signals[sid]

    def filter(self, fid: str) -> np.ndarray:
        if fid not in self._filters:
            self._filters[fid] = np.asarray(filter_series(self.df, fid), dtype=bool)
        return self._filters[fid]

    def build(self, spec: dict) -> np.ndarray:
        spec = validate(spec)
        if spec.get("map"):
            regime = settled_states(self.states, spec["confirm"])
            n = len(self.df)
            flipped = SignalBook(mirrored(self.df), params=self.params)

            def position(pid: str) -> np.ndarray:
                if pid == "cash":
                    return np.zeros(n)
                if pid.startswith(SHORT):
                    return -holding_after(flipped.build(plan_spec(pid)))
                return holding_after(self.build(plan_spec(pid)))

            hold = {pid: position(pid) for pid in set(spec["map"].values())}
            target = np.array([hold[spec["map"][regime[i]]][i] for i in range(n)])
            before = np.r_[0.0, target[:-1]]
            # 1 = go long, 2 = go short, -1 = close. One target at a time, so never long and short together.
            return np.where(target == before, 0, np.where(target > 0, 1, np.where(target < 0, 2, -1))).astype(int)
        if spec.get("regime"):
            trend = self.signal(spec["regime"]["trend"])
            other = self.signal(spec["regime"]["range"])
            in_trend = np.array([state in ("up", "down") for state in self.states], dtype=bool)
            return np.where(in_trend, trend, other).astype(int)
        base = self.signal(spec["entry"])
        buy = base == 1
        sell = base == -1
        if spec.get("filter"):
            buy = buy & self.filter(spec["filter"])
        if spec.get("exit"):
            sell = sell | (self.signal(spec["exit"]) == -1)
        return np.where(buy, 1, np.where(sell, -1, 0)).astype(int)


def build_signal(df: pd.DataFrame, spec: dict, states: list[str] | None = None) -> pd.Series:
    book = SignalBook(df, states)
    return pd.Series(book.build(spec), index=df.index)


def all_specs() -> list[dict]:
    # solo strategies are tested once, on their own. Folding them into every
    # filter and exit pair would multiply the lab without adding a new idea.
    combined = [sid for sid, item in BY_ID.items() if not item.solo]
    specs = [{"entry": sid} for sid in BY_ID]
    for sid in combined:
        for fid in FILTERS:
            specs.append({"entry": sid, "filter": fid})
    for first in combined:
        for second in combined:
            if first != second:
                specs.append({"entry": first, "exit": second})
    for trend in TREND_GROUP:
        for other in RANGE_GROUP:
            specs.append({"regime": {"trend": trend, "range": other}})
    return specs

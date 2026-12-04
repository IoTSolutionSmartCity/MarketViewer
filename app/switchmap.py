"""Which plan to use in each market state, and whether switching still pays.

The map is chosen only on the earlier 70% of the bars. The later 30% is a
check, not part of the choice. A separate timeline shows, with hindsight,
which plan made the most inside each stretch of the same state.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .backtest import market_of
from .plans import SignalBook, all_specs, spec_id, spec_label
from .states import STATE_NAME, annotate
from .util import date_str

MIN_BARS = 120
MIN_STATE_BARS = 20
MIN_SEGMENT = 8
STATES = ("up", "down", "range", "squeeze", "neutral")
_CACHE: dict[tuple, dict] = {}


def position_from_signal(signal: np.ndarray) -> np.ndarray:
    """Position during bar i is decided by the signal on bar i-1 (filled at the open)."""
    sig = np.asarray(signal, dtype=int)
    pos = np.zeros(len(sig), dtype=float)
    holding = 0.0
    for i in range(len(sig)):
        if i > 0:
            if sig[i - 1] == 1:
                holding = 1.0
            elif sig[i - 1] == -1:
                holding = 0.0
        pos[i] = holding
    return pos


def cost_rate(code: str, costs: dict) -> float:
    """One-way cost as a fraction of the position, for ranking plans against each other."""
    market = market_of(code)
    if market == "HK":
        return float(costs["hk_commission_rate"]) + float(costs["hk_stamp_rate"]) + float(costs["hk_slippage_bps"]) / 10000
    if market == "US":
        return float(costs["us_slippage_bps"]) / 10000 + 0.0005
    return float(costs["other_rate"]) + float(costs["other_slippage_bps"]) / 10000


def bar_pnl(open_: np.ndarray, close: np.ndarray, pos: np.ndarray, cost: float) -> np.ndarray:
    """Close-to-close while holding, open-to-close on the entry day, gap only on the exit day."""
    n = len(close)
    out = np.zeros(n)
    for i in range(n):
        gross = 1.0
        if i > 0 and pos[i - 1] > 0 and close[i - 1] > 0 and open_[i] > 0:
            gross *= open_[i] / close[i - 1]
        if pos[i] > 0 and open_[i] > 0:
            gross *= close[i] / open_[i]
        changed = (i == 0 and pos[i] > 0) or (i > 0 and pos[i] != pos[i - 1])
        out[i] = gross - 1 - (cost if changed else 0.0)
    return out


def compound(ret: np.ndarray, mask: np.ndarray | None = None) -> float:
    values = ret if mask is None else np.where(mask, ret, 0.0)
    if len(values) == 0:
        return 0.0
    return float(np.prod(1.0 + values) - 1.0)


def assign_plans(states: list[str], returns: dict[str, np.ndarray], split: int) -> dict[str, str]:
    """Best plan inside each state, using bars before `split`. Cash wins ties and losses."""
    chosen = {}
    arr = np.array(states)
    train = np.arange(len(arr)) < split
    for state in STATES:
        mask = train & (arr == state)
        best_id, best_ret = "cash", 0.0
        if int(mask.sum()) >= MIN_STATE_BARS:
            for pid, series in returns.items():
                gain = compound(series, mask)
                if gain > best_ret:
                    best_id, best_ret = pid, gain
        chosen[state] = best_id
    return chosen


def _segments(states: list[str]) -> list[tuple[int, int, str]]:
    out = []
    start = 0
    for i in range(1, len(states) + 1):
        if i == len(states) or states[i] != states[start]:
            if i - start >= MIN_SEGMENT:
                out.append((start, i, states[start]))
            start = i
    return out


def _plans(frame: pd.DataFrame, states: list[str], code: str, costs: dict):
    book = SignalBook(frame, states)
    open_ = frame["o"].to_numpy(dtype=float)
    close = frame["c"].to_numpy(dtype=float)
    cost = cost_rate(code, costs)
    hold = bar_pnl(open_, close, np.ones(len(frame)), cost)
    returns = {"cash": np.zeros(len(frame))}
    labels = {"cash": "空仓，不买"}
    positions = {"cash": np.zeros(len(frame))}
    for spec in all_specs():
        pid = spec_id(spec)
        pos = position_from_signal(book.build(spec))
        positions[pid] = pos
        returns[pid] = bar_pnl(open_, close, pos, cost)
        labels[pid] = spec_label(spec)
    return returns, labels, positions, hold, cost


def switch_map(frame: pd.DataFrame, code: str, costs: dict) -> dict:
    frame = frame.reset_index(drop=True)
    n = len(frame)
    if n < MIN_BARS:
        return {"empty": True, "message": f"日线只有 {n} 根，至少要 {MIN_BARS} 根才能分成前段选规则、后段检验。"}
    noted = annotate(frame)
    states = noted["states"]
    split = int(n * 0.7)
    returns, labels, positions, hold, _cost = _plans(frame, states, code, costs)
    choice = assign_plans(states, {k: v for k, v in returns.items() if k != "cash"}, split)
    arr = np.array(states)
    stitch_pos = np.zeros(n)
    for i, state in enumerate(states):
        stitch_pos[i] = positions[choice[state]][i]
    stitch = bar_pnl(frame["o"].to_numpy(dtype=float), frame["c"].to_numpy(dtype=float), stitch_pos, cost_rate(code, costs))
    train_mask = np.arange(n) < split
    test_mask = ~train_mask

    rules = []
    for state in STATES:
        train = train_mask & (arr == state)
        test = test_mask & (arr == state)
        pid = choice[state]
        train_ret = compound(returns[pid], train) if int(train.sum()) else None
        test_ret = compound(returns[pid], test) if int(test.sum()) else None
        hold_test = compound(hold, test) if int(test.sum()) else None
        confirmed = bool(
            test_ret is not None and hold_test is not None and test_ret > hold_test
            and (test_ret > 0 or pid == "cash")
        )
        rules.append({
            "state": state,
            "state_name": STATE_NAME[state],
            "plan": pid,
            "label": labels[pid],
            "train_bars": int(train.sum()),
            "test_bars": int(test.sum()),
            "train_ret": train_ret,
            "test_ret": test_ret,
            "hold_test": hold_test,
            "confirmed": confirmed,
            "signal": f"走势变成「{STATE_NAME[state]}」",
        })

    best_single = "cash"
    best_train = 0.0
    for pid, series in returns.items():
        gain = compound(series, train_mask)
        if gain > best_train:
            best_single, best_train = pid, gain

    segments = []
    for start, end, state in _segments(states):
        best_id, best_gain = "cash", compound(returns["cash"][start:end])
        for pid, series in returns.items():
            gain = compound(series[start:end])
            if gain > best_gain:
                best_id, best_gain = pid, gain
        used = choice[state]
        segments.append({
            "start": date_str(frame["ts"].iloc[start]),
            "end": date_str(frame["ts"].iloc[end - 1]),
            "start_ts": int(frame["ts"].iloc[start]),
            "bars": end - start,
            "state": state,
            "state_name": STATE_NAME[state],
            "best": best_id,
            "best_label": labels[best_id],
            "best_ret": best_gain,
            "mapped": used,
            "mapped_label": labels[used],
            "mapped_ret": compound(returns[used][start:end]),
            "in_test": start >= split,
        })

    now = states[-1]
    return {
        "empty": False,
        "split": date_str(frame["ts"].iloc[split]),
        "now_state": now,
        "now_state_name": STATE_NAME[now],
        "now_plan": choice[now],
        "now_label": labels[choice[now]],
        "train_ret": compound(stitch, train_mask),
        "test_ret": compound(stitch, test_mask),
        "hold_train": compound(hold, train_mask),
        "hold_test": compound(hold, test_mask),
        "single_id": best_single,
        "single_label": labels[best_single],
        "single_train": best_train,
        "single_test": compound(returns[best_single], test_mask),
        "rules": rules,
        "segments": segments[-12:],
        "segment_count": len(segments),
    }


def forget_switch_map(code: str) -> None:
    for key in [key for key in _CACHE if key and key[0] == code]:
        _CACHE.pop(key, None)


def cached_switch_map(store, code: str, costs: dict) -> dict:
    rows = store.candles(code, "1d")
    if len(rows) > 8000:
        rows = rows[-8000:]
    if len(rows) < MIN_BARS:
        return {"empty": True, "code": code, "message": f"日线只有 {len(rows)} 根，至少要 {MIN_BARS} 根。"}
    frame = pd.DataFrame(rows).reset_index(drop=True)
    key = (code, int(frame["ts"].iloc[-1]), len(frame), float(frame["c"].iloc[0]), round(cost_rate(code, costs), 6))
    if key not in _CACHE:
        result = switch_map(frame, code, costs)
        result["code"] = code
        _CACHE[key] = result
        if len(_CACHE) > 30:
            _CACHE.pop(next(iter(_CACHE)))
    return _CACHE[key]

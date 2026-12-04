"""Which plan to use in each market state, when to switch, and whether switching pays.

A change of state only counts after it has lasted several closes, and a bar is
always traded with the state known at the previous close. The check is walk-forward:
the map is re-picked several times, each time from earlier bars only, and
scored on the bars that follow.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .backtest import market_of
from .indicators import compute
from .plans import MAP_STATES, SignalBook, all_specs, holding_after, spec_id, spec_label, validate
from .states import STATE_NAME, annotate, settled_states
from .util import date_str

MIN_BARS = 240
MIN_STATE_BARS = 20
MIN_HELD = 10
CONFIRMS = (3, 5, 10)
FOLDS = 6
STATES = MAP_STATES
_CACHE: dict[tuple, dict] = {}
_LATEST: dict[str, dict] = {}


def position_from_signal(signal: np.ndarray) -> np.ndarray:
    """Position during bar i is decided by the signal on bar i-1 (filled at the open)."""
    held = holding_after(signal)
    return np.r_[0.0, held[:-1]] if len(held) else held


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
    before = np.r_[0.0, pos[:-1]]
    last_close = np.r_[1.0, close[:-1]]
    gap = np.ones(len(close))
    np.divide(open_, last_close, out=gap, where=(before > 0) & (last_close > 0) & (open_ > 0))
    day = np.ones(len(close))
    np.divide(close, open_, out=day, where=(pos > 0) & (open_ > 0))
    return gap * day - 1 - cost * (pos != before)


def compound(ret: np.ndarray, mask: np.ndarray | None = None) -> float:
    values = ret if mask is None else np.where(mask, ret, 0.0)
    if len(values) == 0:
        return 0.0
    return float(np.prod(1.0 + values) - 1.0)


def _pick(ids: list[str], logs: np.ndarray, mask: np.ndarray) -> str:
    """Best plan on the masked bars by gain minus half its deepest fall there.

    It must gain in both halves of those bars, or cash wins."""
    where = np.flatnonzero(mask)
    if len(where) < MIN_STATE_BARS:
        return "cash"
    first = np.zeros(logs.shape[1])
    first[where[: len(where) // 2]] = 1.0
    second = mask.astype(float) - first
    gain_1 = logs @ first
    gain_2 = logs @ second
    held = (logs != 0) @ mask.astype(float)
    path = np.cumsum(logs[:, where], axis=1)
    fall = (np.maximum.accumulate(path, axis=1) - path).max(axis=1)
    score = np.where((gain_1 > 0) & (gain_2 > 0) & (held >= MIN_HELD), gain_1 + gain_2 - 0.5 * fall, -np.inf)
    best = int(np.argmax(score))
    return ids[best] if np.isfinite(score[best]) else "cash"


def assign_plans(states: list[str], returns: dict[str, np.ndarray], split: int) -> dict[str, str]:
    """Best plan inside each state, using bars before `split`. `states` is what was known before each bar."""
    ids = [pid for pid in returns if pid != "cash"]
    logs = np.log1p(np.vstack([returns[pid] for pid in ids])) if ids else np.zeros((0, len(states)))
    arr = np.array(states)
    early = np.arange(len(arr)) < split
    return {state: (_pick(ids, logs, early & (arr == state)) if ids else "cash") for state in STATES}


def _plans(frame: pd.DataFrame, states: list[str], code: str, costs: dict):
    book = SignalBook(frame, states)
    open_ = frame["o"].to_numpy(dtype=float)
    close = frame["c"].to_numpy(dtype=float)
    cost = cost_rate(code, costs)
    n = len(frame)
    returns = {"cash": np.zeros(n)}
    labels = {"cash": "空仓，不买"}
    held = {"cash": np.zeros(n)}
    for spec in all_specs():
        pid = spec_id(spec)
        held[pid] = holding_after(book.build(spec))
        returns[pid] = bar_pnl(open_, close, np.r_[0.0, held[pid][:-1]], cost)
        labels[pid] = spec_label(spec)
    hold = bar_pnl(open_, close, np.ones(n), cost)
    return returns, labels, held, hold, cost


def _stitch(choice: dict[str, str], known: list[str], held: dict[str, np.ndarray], lo: int, hi: int) -> np.ndarray:
    """Position on bars lo..hi-1: the mapped plan's holding as of the previous close."""
    out = np.zeros(hi - lo)
    for i in range(max(lo, 1), hi):
        out[i - lo] = held[choice[known[i]]][i - 1]
    return out


def _watch(frame: pd.DataFrame, ind: dict, choice: dict, labels: dict, regime_now: str) -> list[dict]:
    """What the latest bar would need for each state, with today's numbers."""
    close = float(frame["c"].iloc[-1])

    def last(name):
        value = float(ind[name].iloc[-1])
        return value if math.isfinite(value) else None

    adx, ma20, ma60 = last("adx"), last("sma20"), last("sma60")
    high = frame["h"].astype(float).rolling(20).max()
    low = frame["l"].astype(float).rolling(20).min()
    rising = len(frame) > 40 and high.iloc[-1] > high.iloc[-21] and low.iloc[-1] > low.iloc[-21]
    falling = len(frame) > 40 and high.iloc[-1] < high.iloc[-21] and low.iloc[-1] < low.iloc[-21]
    width = ind["boll_width"].to_numpy(dtype=float)[-126:]
    width = width[np.isfinite(width)]
    rank = float(np.mean(width <= width[-1])) if len(width) >= 20 else None

    def check(text, ok):
        return {"text": text, "ok": bool(ok)}

    def num(value, digits=1):
        return "无" if value is None else f"{value:.{digits}f}"

    trend = check(f"ADX 高于 25（现在 {num(adx)}）", adx is not None and adx > 25)
    needs = {
        "up": [trend,
               check(f"收盘 {close:.3f} 在 20 均线 {num(ma20, 3)} 和 60 均线 {num(ma60, 3)} 上方", ma20 and ma60 and close > ma20 and close > ma60),
               check("近 20 根的最高和最低都比 20 根前高", rising)],
        "down": [trend,
                 check(f"收盘 {close:.3f} 在 20 均线 {num(ma20, 3)} 和 60 均线 {num(ma60, 3)} 下方", ma20 and ma60 and close < ma20 and close < ma60),
                 check("近 20 根的最高和最低都比 20 根前低", falling)],
        "range": [check(f"ADX 低于 20（现在 {num(adx)}）", adx is not None and adx < 20)],
        "squeeze": [check(f"布林带宽在近半年最窄的 20% 以内（现在排在 {num(None if rank is None else rank * 100, 0)}%）", rank is not None and rank <= 0.2)],
        "neutral": [check("上面几种都不满足", False)],
    }
    return [
        {"state": state, "state_name": STATE_NAME[state], "plan": choice[state], "label": labels[choice[state]],
         "current": state == regime_now, "checks": needs[state]}
        for state in STATES
    ]


def switch_map(frame: pd.DataFrame, code: str, costs: dict) -> dict:
    frame = frame.reset_index(drop=True)
    n = len(frame)
    if n < MIN_BARS:
        return {"empty": True, "message": f"日线只有 {n} 根，至少要 {MIN_BARS} 根（大约一年）才能一段一段地检验换挡。"}
    ind = compute(frame)
    states = annotate(frame, ind)["states"]
    returns, labels, held, hold, cost = _plans(frame, states, code, costs)
    ids = [pid for pid in returns if pid != "cash"]
    logs = np.log1p(np.vstack([returns[pid] for pid in ids]))
    open_ = frame["o"].to_numpy(dtype=float)
    close = frame["c"].to_numpy(dtype=float)
    ts = frame["ts"].to_numpy(dtype=np.int64)
    index = np.arange(n)
    settled = {need: settled_states(states, need) for need in CONFIRMS}
    seen = {need: [line[0]] + line[:-1] for need, line in settled.items()}

    def fit(upto: int) -> tuple[int, dict[str, str]]:
        """How many closes confirm a change, and the plan per state, both chosen on bars before `upto`."""
        best = None
        for need in CONFIRMS:
            arr = np.array(seen[need])
            pick = {state: _pick(ids, logs, (index < upto) & (arr == state)) for state in STATES}
            gain = float(np.log1p(bar_pnl(open_[:upto], close[:upto], _stitch(pick, seen[need], held, 0, upto), cost)).sum())
            if best is None or gain > best[0]:
                best = (gain, need, pick)
        return best[1], best[2]

    start = n // 2
    step = max(40, math.ceil((n - start) / FOLDS))
    bounds = list(range(start, n, step))
    fits = [fit(a) for a in bounds]
    picks = [pick for _need, pick in fits]
    singles = [_pick(ids, logs, index < a) for a in bounds]
    map_pos = np.zeros(n)
    single_pos = np.zeros(n)
    used = ["cash"] * n
    confirm, final = fit(n)
    regime = settled[confirm]
    known = list(seen[confirm])
    for fold, a in enumerate(bounds):
        b = min(a + step, n)
        need, pick = fits[fold]
        map_pos[a:b] = _stitch(pick, seen[need], held, a, b)
        single_pos[a:b] = np.r_[0.0, held[singles[fold]][:-1]][a:b]
        for i in range(a, b):
            known[i] = seen[need][i]
            used[i] = pick[known[i]]
    known_arr = np.array(known)
    test = index >= start
    map_ret = bar_pnl(open_, close, map_pos, cost)
    single_ret = bar_pnl(open_, close, single_pos, cost)
    final_single = _pick(ids, logs, index < n)

    rules = []
    for state in STATES:
        inside = known_arr == state
        tested = test & inside
        bars = int(tested.sum())
        got = compound(map_ret, tested) if bars else None
        base = compound(hold, tested) if bars else None
        rules.append({
            "state": state,
            "state_name": STATE_NAME[state],
            "plan": final[state],
            "label": labels[final[state]],
            "share": float(inside.mean()),
            "bars": int(inside.sum()),
            "fit_ret": compound(returns[final[state]], inside),
            "test_bars": bars,
            "test_ret": got,
            "hold_test": base,
            "same": sum(1 for pick in picks if pick[state] == final[state]),
            "folds": len(picks),
            "confirmed": bool(bars and got > base and (got > 0 or final[state] == "cash")),
        })

    log = []
    run = start
    for i in range(start + 1, n + 1):
        if i < n and known[i] == known[run] and used[i] == used[run]:
            continue
        piece = slice(run, i)
        log.append({
            "start": date_str(ts[run]),
            "start_ts": int(ts[run]),
            "bars": i - run,
            "state": known[run],
            "state_name": STATE_NAME[known[run]],
            "plan": used[run],
            "label": labels[used[run]],
            "why": "走势变了" if run == start or known[run] != known[run - 1] else "重新挑选",
            "ret": compound(map_ret[piece]),
            "hold": compound(hold[piece]),
        })
        run = i

    def deepest(ret: np.ndarray) -> np.ndarray:
        equity = np.cumprod(1.0 + ret[start:])
        return 1.0 - equity / np.maximum.accumulate(equity)

    falls = deepest(map_ret)
    hold_fall = float(deepest(hold).max())
    since = n - 1
    while since > 0 and regime[since - 1] == regime[-1]:
        since -= 1
    raw_run = 1
    while raw_run < n and states[-raw_run - 1] == states[-1]:
        raw_run += 1
    now_plan = final[regime[-1]]
    target = held[now_plan][-1]
    before = held[final[regime[-2]]][-2]
    action = "buy" if target > before else "sell" if target < before else "hold" if target else "flat"
    pending = None
    if states[-1] not in ("neutral", regime[-1]):
        pending = {
            "state": states[-1], "state_name": STATE_NAME[states[-1]], "count": raw_run, "need": confirm,
            "plan": final[states[-1]], "label": labels[final[states[-1]]],
        }
    total_map = compound(map_ret, test)
    total_single = compound(single_ret, test)
    total_hold = compound(hold, test)
    spec = validate({"map": final, "confirm": confirm})
    return {
        "empty": False,
        "as_of": date_str(ts[-1]),
        "as_of_ts": int(ts[-1]),
        "confirm": confirm,
        "spec": spec,
        "map_id": spec_id(spec),
        "now": {
            "state": regime[-1], "state_name": STATE_NAME[regime[-1]],
            "since": date_str(ts[since]), "since_ts": int(ts[since]), "bars": n - since,
            "plan": now_plan, "label": labels[now_plan],
            "holding": bool(target), "action": action,
            "raw_state": states[-1], "raw_state_name": STATE_NAME[states[-1]],
            "pending": pending,
        },
        "watch": _watch(frame, ind, final, labels, regime[-1]),
        "rules": rules,
        "check": {
            "from": date_str(ts[start]), "from_ts": int(ts[start]), "bars": n - start, "folds": len(bounds),
            "map_ret": total_map, "single_ret": total_single, "hold_ret": total_hold,
            "single_label": labels[final_single],
            "switches": sum(1 for row in log if row["why"] == "走势变了") - 1,
            # More return than holding is not enough if the worst fall along the way was deeper.
            "verified": bool(total_map > 0 and total_map > total_hold and float(falls.max()) <= hold_fall),
            "beats_single": bool(total_map > total_single),
            "dd_now": float(falls[-1]), "dd_max": float(falls.max()), "hold_dd": hold_fall,
        },
        "log": log[-12:],
        "log_count": len(log),
    }


def forget_switch_map(code: str) -> None:
    _LATEST.pop(code, None)
    for key in [key for key in _CACHE if key and key[0] == code]:
        _CACHE.pop(key, None)


def switch_brief(code: str, last_ts: int | None) -> dict | None:
    """The already-computed map for the list page, or None when the newest bar is not in it yet."""
    found = _LATEST.get(code)
    if not found or found.get("empty") or found.get("as_of_ts") != last_ts:
        return None
    now = found["now"]
    return {
        "regime": now["state"], "regime_bars": now["bars"], "plan_label": now["label"], "action": now["action"],
        "pending": now["pending"], "verified": found["check"]["verified"],
    }


def cached_switch_map(store, code: str, costs: dict) -> dict:
    rows = store.candles(code, "1d")
    if len(rows) > 8000:
        rows = rows[-8000:]
    if len(rows) < MIN_BARS:
        return {"empty": True, "code": code, "message": f"日线只有 {len(rows)} 根，至少要 {MIN_BARS} 根（大约一年）。"}
    frame = pd.DataFrame(rows).reset_index(drop=True)
    key = (code, int(frame["ts"].iloc[-1]), len(frame), float(frame["c"].iloc[0]), float(frame["c"].iloc[-1]),
           round(cost_rate(code, costs), 6))
    if key not in _CACHE:
        result = switch_map(frame, code, costs)
        result["code"] = code
        _CACHE[key] = result
        if len(_CACHE) > 300:
            _CACHE.pop(next(iter(_CACHE)))
    _LATEST[code] = _CACHE[key]
    return _CACHE[key]

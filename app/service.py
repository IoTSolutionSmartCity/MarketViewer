"""Builds the numbers the pages show. No Futu import."""

from __future__ import annotations

import hashlib
import json
import re
import time

import numpy as np
import pandas as pd

from .backtest import DISCLAIMER, evaluate, lot_of, run_backtest
from .indicators import CHART_LINES, DOCS, compute
from .indicators import atr as atr_fn
from .lab import plan_detail, run_lab
from .plans import FILTERS, KIND_NAME, SignalBook, all_specs, spec_id, spec_kind, spec_label, validate
from .states import STATE_NAME, annotate
from .strategies import BY_ID, STRATEGIES, get_strategy
from .util import date_str

CHART_LIMIT = {
    "1m": 1500, "5m": 1500, "15m": 1200, "30m": 1000,
    "1h": 1000, "1d": 2500, "1w": 1500, "1mo": 800,
}
CALC_LIMIT = 8000
_CACHE: dict = {}
_LAB: dict = {}
LAST_STATE: dict = {}
_SIGNAL: dict = {}
MAJOR_TURNS = {"one_two_three", "macd_div", "rsi_div"}

SESSION_NAME = {
    "NONE": "未开盘",
    "AUCTION": "竞价",
    "WAITING_OPEN": "等待开盘",
    "MORNING": "早盘",
    "REST": "午休",
    "AFTERNOON": "午盘",
    "CLOSED": "已收盘",
    "PRE_MARKET_BEGIN": "盘前",
    "PRE_MARKET_END": "盘前结束",
    "AFTER_HOURS_BEGIN": "盘后",
    "AFTER_HOURS_END": "盘后结束",
    "NIGHT_OPEN": "夜盘",
    "NIGHT_END": "夜盘结束",
}

LINE_DOCS = {
    "sma5": {"label": "MA5", "group": "均线", "text": "最近 5 根收盘价的平均。最贴近价格，反映一周左右的短线成本。价格在它上方说明短线偏强。"},
    "sma10": {"label": "MA10", "group": "均线", "text": "最近 10 根收盘价的平均，约两周的成本线。常和 MA20 组合看金叉、死叉。"},
    "sma20": {"label": "MA20", "group": "均线", "text": "最近 20 根收盘价的平均，约一个月。短线趋势的分界：跌破常被视为转弱的第一信号。"},
    "sma60": {"label": "MA60", "group": "均线", "text": "最近 60 根收盘价的平均，约一个季度。中期趋势线，跌破常被视为中期转弱。"},
    "ema9": {"label": "EMA9", "group": "均线", "text": "9 根指数均线。强势回踩用它当回踩支撑和移动止损：收盘跌破就走。"},
    "ema21": {"label": "EMA21", "group": "均线", "text": "21 根指数均线。强势回踩要求收盘在它上方，回踩打到它附近时质量下降。"},
    "ema50": {"label": "EMA50", "group": "均线", "text": "50 根指数均线。9 > 21 > 50 且三条都向上，才算这套策略要的上升结构。"},
    "ema20": {"label": "EMA20", "group": "均线", "text": "20 根指数均线：越近的价格权重越大，比 MA20 拐得更快。"},
    "boll_mid": {"label": "布林中轨", "group": "通道", "text": "就是 20 根均线。布林回归策略在这里卖出；跌破中轨是趋势转弱的确认。"},
    "boll_up": {"label": "布林上轨", "group": "通道", "text": "中轨加 2 倍标准差。价格贴着上轨走代表强势；带宽放大加贴上轨常是趋势启动。"},
    "boll_low": {"label": "布林下轨", "group": "通道", "text": "中轨减 2 倍标准差。跌破下轨代表短期跌得很远，回归策略在这里买。"},
    "dif": {"label": "DIF", "group": "MACD", "text": "12 根和 26 根指数均线的差。大于 0 表示短期均价高于长期均价（偏多）。"},
    "dea": {"label": "DEA", "group": "MACD", "text": "DIF 的 9 根指数均线，是 DIF 的信号线。DIF 上穿 DEA 叫金叉。"},
    "macd": {"label": "MACD 柱", "group": "MACD", "text": "2 ×（DIF − DEA）。柱子由负转正是金叉；柱子越来越短表示动能在减弱。"},
    "rsi14": {"label": "RSI14", "group": "摆动", "text": "最近 14 根涨的力量占总力量的比例，0 到 100。高于 70 涨得急，低于 30 跌得急，50 是多空分界。"},
    "k": {"label": "KDJ-K", "group": "摆动", "text": "收盘价在最近 9 根高低区间里的位置（平滑后）。高于 80 在高位，低于 20 在低位。"},
    "d": {"label": "KDJ-D", "group": "摆动", "text": "K 的平滑线。K 上穿 D 叫金叉，在低位出现更有意义。"},
    "j": {"label": "KDJ-J", "group": "摆动", "text": "3K − 2D，最敏感。大于 100 或小于 0 是极端值。"},
    "atr14": {"label": "ATR14", "group": "波动", "text": "平均每根K线的真实波动幅度。不表示方向，用来定止损距离（常用 2 倍 ATR）和仓位大小。"},
    "adx": {"label": "ADX", "group": "趋势强度", "text": "趋势有多强，不管方向。大于 25 视为有趋势（用趋势策略），小于 20 视为震荡（用回归策略）。"},
    "obv": {"label": "OBV", "group": "量能", "text": "上涨日加成交量、下跌日减成交量的累计。价格新高而 OBV 不新高，可能是假突破。"},
    "cmf": {"label": "CMF", "group": "量能", "text": "最近 20 根的资金流向，-1 到 1。大于 0.1 资金流入，小于 -0.1 资金流出。"},
    "vol_ratio": {"label": "量比", "group": "量能", "text": "本根成交量 ÷ 前 5 根平均成交量。大于 1.5 是放量，小于 0.7 是缩量。"},
}

TURN_NAME = {
    "state": "走势切换",
    "one_two_three": "1-2-3 转折",
    "macd_div": "MACD 背离",
    "rsi_div": "RSI 背离",
    "swing_break": "突破前高/前低",
}


def _frame(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["ts", "o", "h", "l", "c", "v", "turnover_rate"])
    return pd.DataFrame(rows).sort_values("ts").reset_index(drop=True)


def _costs_key(costs: dict) -> str:
    raw = json.dumps(costs, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def _line(times, series) -> list[dict]:
    points = []
    for ts, value in zip(times, series.to_numpy(dtype=float)):
        if value == value:
            points.append({"time": int(ts), "value": float(value)})
    return points


def _flatten(stats: dict) -> dict:
    return {
        "n": stats.get("n"),
        "win_rate": stats.get("win_rate"),
        "avg_win": stats.get("avg_win"),
        "avg_loss": stats.get("avg_loss"),
        "payoff": stats.get("payoff"),
        "max_dd": stats.get("max_dd"),
        "expectancy": stats.get("expectancy"),
        "ret": stats.get("ret"),
        "too_few": bool(stats.get("too_few")),
    }


def mark_turns(turns: list[dict], states: list[str]) -> list[dict]:
    out = []
    last_into: dict[str, int] = {}
    for turn in turns:
        major = turn["kind"] in MAJOR_TURNS
        if turn["kind"] == "state":
            i = turn["index"]
            into = states[i] if i < len(states) else ""
            # Only entering a trend is major, and flicker back into the same trend within 10 bars is not.
            major = into in ("up", "down") and i - last_into.get(into, -99) > 10
            if into in ("up", "down"):
                last_into[into] = i
        text = turn["text"]
        if any(word in text for word in ("底背离", "转涨", "升破", "变为上涨")):
            direction = "up"
        elif any(word in text for word in ("顶背离", "转跌", "跌破", "变为下跌")):
            direction = "down"
        else:
            direction = "flat"
        out.append({**turn, "major": major, "dir": direction, "kind_name": TURN_NAME.get(turn["kind"], turn["kind"])})
    return out


def evaluate_all(df: pd.DataFrame, code: str, costs: dict, lot: int, cash: float,
                 only: list[str] | None = None, keep_curves: bool = False) -> dict:
    noted = annotate(df)
    chosen = [get_strategy(sid) for sid in only] if only else list(STRATEGIES)
    results = {}
    for strategy in chosen:
        results[strategy.id] = evaluate(
            df, strategy, code, costs, noted["states"], lot_size=lot, cash=cash, keep_curves=keep_curves,
        )
    return {"results": results, "states": noted["states"], "turns": mark_turns(noted["turns"], noted["states"])}


def forget_code(code: str) -> None:
    """Drop in-memory results so a stock with deleted bars is not served from cache."""
    from .switchmap import forget_switch_map
    forget_switch_map(code)
    for key in [key for key in _CACHE if key and key[0] == code]:
        _CACHE.pop(key, None)
    for key in [key for key in _LAB if key and key[0] == code]:
        _LAB.pop(key, None)
    for key in [key for key in LAST_STATE if key and key[0] == code]:
        LAST_STATE.pop(key, None)


def compute_fit(store, code: str, k: str, costs: dict, lot: int, cash: float = 100_000) -> dict | None:
    rows = store.candles(code, k)
    clipped = False
    if len(rows) > CALC_LIMIT:
        rows = rows[-CALC_LIMIT:]
        clipped = True
    if len(rows) < 30:
        return None
    key = (code, k, int(rows[-1]["ts"]), len(rows), rows[0]["c"], _costs_key(costs), int(cash), int(lot or 0))
    if key in _CACHE:
        return _CACHE[key]
    pack = evaluate_all(_frame(rows), code, costs, lot, cash, keep_curves=False)
    pack["clipped"] = clipped
    if pack["states"]:
        LAST_STATE[(code, k)] = pack["states"][-1]
    for sid, item in pack["results"].items():
        for state, stats in item["by_state"].items():
            store.save_fit(code, k, sid, state, stats, item["sample"], item["params"],
                           item["rank"].get(state, item["rank"].get("ALL")))
    _CACHE[key] = pack
    if len(_CACHE) > 40:
        _CACHE.pop(next(iter(_CACHE)))
    return pack


def _best(results: dict, state: str):
    ranked = []
    for sid, item in results.items():
        stats = item["by_state"].get(state)
        if not stats or (stats.get("n") or 0) < 5:
            stats = item["by_state"].get("ALL")
        if not stats or not stats.get("n"):
            continue
        trusted = 0 if stats.get("too_few") else 1
        score = item["rank"].get(state, item["rank"].get("ALL"))
        score = float(score) if score is not None else -1e9
        ranked.append((trusted, score, sid, stats))
    if not ranked:
        return STRATEGIES[0], None
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    sid = ranked[0][2]
    return BY_ID[sid], ranked[0][3]


def _fit_rows(pack: dict) -> list[dict]:
    rows = []
    for sid, item in pack["results"].items():
        for state, stats in item["by_state"].items():
            rows.append({
                "strategy": sid,
                "name": item["name"],
                "state": state,
                "state_name": STATE_NAME.get(state, state),
                "sample": item["sample"],
                "params": item["params"],
                **_flatten(stats),
            })
    return rows


def _chart_candles(frame: pd.DataFrame, states: list[str]) -> list[dict]:
    o = frame["o"].to_numpy(dtype=float)
    h = frame["h"].to_numpy(dtype=float)
    lo = frame["l"].to_numpy(dtype=float)
    c = frame["c"].to_numpy(dtype=float)
    v = np.nan_to_num(frame["v"].to_numpy(dtype=float), nan=0.0)
    ts = frame["ts"].to_numpy(dtype=np.int64)
    return [
        {
            "time": int(ts[i]), "open": float(o[i]), "high": float(h[i]), "low": float(lo[i]),
            "close": float(c[i]), "volume": float(v[i]),
            "state": states[i] if i < len(states) else "neutral",
        }
        for i in range(len(frame))
    ]


def _plan_numbers(strategy, price: float, ind: dict, cash: float, code: str, lot: int) -> dict:
    atr_value = ind["atr14"].iloc[-1]
    atr_value = float(atr_value) if atr_value == atr_value else price * 0.02
    if strategy.group == "回归":
        stop = price - 1.5 * atr_value
        mid = ind["boll_mid"].iloc[-1]
        target = float(mid) if mid == mid and float(mid) > price else price + atr_value
    else:
        stop = price - 2 * atr_value
        target = price + 2 * (price - stop)
    distance = max(price - stop, price * 0.005)
    qty = int((cash * 0.01) / distance) if distance > 0 else 0
    lot_size = lot_of(code, lot)
    qty = max(qty, lot_size)
    if lot_size > 1:
        qty = (qty // lot_size) * lot_size
    return {"stop": stop, "target": target, "qty": qty, "atr": atr_value}


def stock_view(store, code: str, k: str, costs: dict, cash: float = 100_000) -> dict:
    meta = store.stock(code) or {"code": code, "name": code, "lot_size": 0, "last_update": None}
    lot = int(meta.get("lot_size") or 0)
    bounds_key = "1d" if k in ("1d", "1w", "1mo") else "1m"
    bounds = store.bounds(code, bounds_key)
    pack = compute_fit(store, code, k, costs, lot, cash)
    if pack is None:
        return {
            "code": code,
            "name": meta.get("name") or code,
            "k": k,
            "disclaimer": DISCLAIMER,
            "empty": True,
            "message": "这只股票还没有足够的本地K线。回到总览勾选监控，下载完成后再打开。",
            "first": date_str(bounds["first"]) if bounds.get("first") else None,
            "last": date_str(bounds["last"]) if bounds.get("last") else None,
            "count": bounds.get("n") or 0,
            "monitored": bool(meta.get("monitored")),
        }
    frame = _frame(store.candles(code, k)[-CALC_LIMIT:])
    if len(pack["states"]) != len(frame):
        pack = evaluate_all(frame, code, costs, lot, cash)
    states_all = pack["states"]
    limit = CHART_LIMIT.get(k, 1500)
    start = max(0, len(frame) - limit)
    view = frame.iloc[start:].reset_index(drop=True)
    states = states_all[start:]
    ind = compute(frame)
    first_ts = int(view["ts"].iloc[0])
    lines = {}
    for name in CHART_LINES:
        if name in ind:
            lines[name] = [point for point in _line(frame["ts"], ind[name]) if point["time"] >= first_ts]
    markers = {}
    for sid, item in pack["results"].items():
        markers[sid] = [mark for mark in item.get("markers") or [] if mark["time"] >= first_ts]
    turns = [turn for turn in pack["turns"] if turn["ts"] >= first_ts]
    state_now = states[-1] if states else "neutral"
    strategy, stats = _best(pack["results"], state_now)
    price = float(view["c"].iloc[-1])
    numbers = _plan_numbers(strategy, price, ind, cash, code, lot)
    item = pack["results"].get(strategy.id) or {}
    fresh = 0
    signal_time = None
    for mark in reversed(item.get("markers") or []):
        fresh = 1 if mark["side"] == "buy" else -1
        signal_time = mark["time"]
        break
    prev_close = float(frame["c"].iloc[-2]) if len(frame) > 1 else price
    snapshot = {}
    for name in ("sma20", "sma60", "rsi14", "dif", "adx", "atr14", "k", "cmf", "vol_ratio"):
        raw = ind[name].iloc[-1]
        snapshot[name] = None if raw != raw else float(raw)
    return {
        "code": code,
        "name": meta.get("name") or code,
        "k": k,
        "disclaimer": DISCLAIMER,
        "empty": False,
        "monitored": bool(meta.get("monitored")),
        "clipped": bool(pack.get("clipped")),
        "first": date_str(bounds["first"]) if bounds.get("first") else None,
        "last": date_str(bounds["last"]) if bounds.get("last") else None,
        "count": bounds.get("n") or 0,
        "price": price,
        "change": (price / prev_close - 1) if prev_close else None,
        "candles": _chart_candles(view, states),
        "indicators": lines,
        "markers": markers,
        "turns": turns[-200:],
        "fit": _fit_rows(pack),
        "snapshot": snapshot,
        "state": state_now,
        "state_name": STATE_NAME.get(state_now, state_now),
        "current": {
            "strategy": strategy.id,
            "name": strategy.name,
            "group": strategy.group,
            "summary": strategy.summary,
            "fails": strategy.fails,
            "signal": {1: "买入", -1: "卖出"}.get(fresh, "观望"),
            "signal_time": signal_time,
            "state_name": STATE_NAME.get(state_now, state_now),
            "entry": price,
            "stop": numbers["stop"],
            "target": numbers["target"],
            "qty": numbers["qty"],
            "cash_used": cash,
            "too_few": bool(stats.get("too_few")) if stats else True,
            "expectancy": None if not stats else stats.get("expectancy"),
            "n": None if not stats else stats.get("n"),
            "sample": item.get("sample"),
            "params": item.get("params"),
        },
        "last_update": meta.get("last_update"),
    }


def _lab_frame(store, code: str, k: str, start: int | None, end: int | None):
    rows = store.candles(code, k, start, end)
    clipped = len(rows) > CALC_LIMIT
    if clipped:
        rows = rows[-CALC_LIMIT:]
    return _frame(rows), clipped


def lab(store, code: str, k: str, costs: dict, cash: float, start: int | None, end: int | None,
        short: bool = False) -> dict:
    meta = store.stock(code) or {"lot_size": 0, "name": code}
    frame, clipped = _lab_frame(store, code, k, start, end)
    if len(frame) < 120:
        return {
            "disclaimer": DISCLAIMER,
            "empty": True,
            "message": f"这个区间只有 {len(frame)} 根K线。至少需要 120 根，才能拆成前 70% 选方案、后 30% 检验。",
        }
    lot = int(meta.get("lot_size") or 0)
    key = (code, k, start, end, int(frame["ts"].iloc[-1]), len(frame), float(frame["c"].iloc[0]),
           _costs_key(costs), int(cash), short)
    if key in _LAB:
        result = _LAB[key]
    else:
        started = time.time()
        result = run_lab(frame, code, costs, lot, cash, short)
        result["seconds"] = round(time.time() - started, 2)
        _LAB[key] = result
        if not short:
            _LAB[(code, k, "latest")] = result
        if len(_LAB) > 30:
            _LAB.pop(next(iter(_LAB)))
    limit = CHART_LIMIT.get(k, 1500)
    view_start = max(0, len(frame) - limit)
    view = frame.iloc[view_start:].reset_index(drop=True)
    states = result["states"][view_start:]
    first_ts = int(view["ts"].iloc[0])
    turns = mark_turns([turn for turn in result["turns"] if turn["ts"] >= first_ts], result["states"])
    detail = plan_detail(frame, result["best"]["spec"], code, costs, lot, cash, result["states"], short) if result.get("best") else None
    out = {key2: value for key2, value in result.items() if key2 not in ("states", "turns")}
    out.update({
        "empty": False,
        "clipped": clipped,
        "code": code,
        "name": meta.get("name") or code,
        "k": k,
        "candles": _chart_candles(view, states),
        "turns": turns[-300:],
        "detail": _trim_detail(detail, first_ts) if detail else None,
        "filters": FILTERS,
        "kinds": KIND_NAME,
        "borrow_rate": float(costs.get("short_borrow_rate", 0.03)),
    })
    return out


def _trim_detail(detail: dict, first_ts: int) -> dict:
    detail = dict(detail)
    detail["equity"] = [p for p in detail["equity"] if p["time"] >= first_ts]
    detail["hold"] = [p for p in detail["hold"] if p["time"] >= first_ts]
    detail["markers"] = [m for m in detail["markers"] if m["time"] >= first_ts]
    return detail


def lab_plan(store, code: str, k: str, spec: dict, costs: dict, cash: float,
             start: int | None, end: int | None, short: bool = False) -> dict:
    meta = store.stock(code) or {"lot_size": 0}
    frame, _clipped = _lab_frame(store, code, k, start, end)
    if len(frame) < 60:
        raise ValueError("K线太少")
    detail = plan_detail(frame, validate(spec), code, costs, int(meta.get("lot_size") or 0), cash, short=short)
    limit = CHART_LIMIT.get(k, 1500)
    first_ts = int(frame["ts"].iloc[max(0, len(frame) - limit)])
    return _trim_detail(detail, first_ts)


def latest_lab(code: str, k: str) -> dict | None:
    return _LAB.get((code, k, "latest"))


def applied_plan(store, code: str, costs: dict, cash: float = 100_000) -> dict:
    """The one combination a stock may trade: verified on daily bars, not hand-picked."""
    from .lab import choose_applied

    from .switchmap import cached_switch_map

    packed = lab(store, code, "1d", costs, cash, None, None)
    if packed.get("empty"):
        return {"ok": False, "code": code, "k": "1d", "message": packed.get("message") or "日线不够，还不能验证。"}
    switching = cached_switch_map(store, code, costs)
    proof = None if switching.get("empty") else switching["check"]
    if proof and proof["verified"] and proof["beats_single"]:
        # Switching is used only when, on bars it had not seen, it beat both holding and the best single plan.
        return {
            "ok": True, "code": code, "k": "1d", "kind": "map", "kind_name": "按走势换挡",
            "id": switching["map_id"], "spec": switching["spec"], "label": spec_label(switching["spec"]),
            "check": proof, "now": switching["now"], "message": "",
        }
    ranking = packed.get("ranking") or []
    chosen = choose_applied(ranking)
    passed = sum(1 for row in ranking if row.get("holds") and row.get("beats_hold"))
    out = {
        "ok": bool(chosen),
        "code": code,
        "k": "1d",
        "checked": len(ranking),
        "passed": passed,
        "hold_test": (packed.get("hold") or {}).get("test"),
        "map_note": "" if not proof else (
            "换挡表在检验期没有做到「比一直持有赚得多，而且中途跌得不更深」，所以不用它。" if not proof["verified"]
            else "换挡表在检验期没有比只用一套更好，所以用固定的一套。"),
    }
    if not chosen:
        out["message"] = "日线模拟跑完了。没有一套在后 30% 又赚钱、又跑赢一直持有，所以不会用到这只股票上。"
        return out
    out.update({
        "id": chosen["id"],
        "spec": chosen["spec"],
        "label": chosen["label"],
        "kind": chosen["kind"],
        "kind_name": chosen["kind_name"],
        "train": chosen["train"],
        "test": chosen["test"],
        "message": "",
    })
    return out


def _downsample(points: list[dict], limit: int) -> list[dict]:
    if len(points) <= limit:
        return points
    step = len(points) / limit
    picked = [points[int(i * step)] for i in range(limit)]
    if picked[-1] is not points[-1]:
        picked.append(points[-1])
    return picked


def anchor_perf(store, anchor: dict, costs: dict) -> dict:
    """Pretend the plan was started at the anchor bar: buy at the next open, then follow its signals."""
    rows = store.candles(anchor["code"], anchor["k"])[-CALC_LIMIT:]
    if not rows:
        return {"status": "没有K线"}
    frame = _frame(rows)
    ts = frame["ts"].to_numpy(dtype=np.int64)
    found = np.flatnonzero(ts == int(anchor["start_ts"]))
    if found.size == 0:
        later = np.flatnonzero(ts > int(anchor["start_ts"]))
        if later.size == 0:
            return {"status": "等待下一根K线", "bars": 0, "ret": None, "hold": None}
        index = max(int(later[0]) - 1, 0)
    else:
        index = int(found[0])
    if index + 1 >= len(frame):
        return {"status": "等待下一根K线", "bars": 0, "ret": None, "hold": None}
    spec = validate(anchor["spec"])
    states = annotate(frame)["states"] if spec.get("regime") else None
    signal = SignalBook(frame, states).build(spec)
    forced = np.zeros(len(frame), dtype=int)
    forced[index] = 1
    forced[index + 1:] = signal[index + 1:]
    atr = atr_fn(frame["h"].astype(float), frame["l"].astype(float), frame["c"].astype(float), 14)
    meta = store.stock(anchor["code"]) or {}
    result = run_backtest(
        frame, pd.Series(forced), anchor["code"], costs, states, 100_000, start=index,
        lot_size=int(meta.get("lot_size") or 0), atr=atr, full=True,
    )
    start_price = float(frame["o"].iloc[index + 1])
    last = float(frame["c"].iloc[-1])
    return {
        "status": "持有中" if result.get("open") else "空仓",
        "bars": len(frame) - index - 1,
        "ret": result["stats"]["ret"],
        "hold": (last / start_price - 1) if start_price else None,
        "trades": result["trades"],
        "open": result.get("open"),
        "equity": _downsample(result["equity"], 300),
        "entry_price": start_price,
        "last": last,
    }


def anchors_with_perf(store, costs: dict, code: str | None = None) -> list[dict]:
    out = []
    for anchor in store.anchors(code):
        try:
            perf = anchor_perf(store, anchor, costs)
        except Exception as exc:
            perf = {"status": f"算不出来：{exc}"}
        out.append({**anchor, "perf": perf, "kind_name": KIND_NAME[spec_kind(anchor["spec"])]})
    return out


def make_anchor(store, code: str, k: str, spec: dict, source: str, note: str = "") -> dict:
    spec = validate(spec)
    rows = store.candles(code, k)
    if not rows:
        raise ValueError("这只股票没有本地K线，不能加锚点")
    last = rows[-1]
    anchor_id = store.add_anchor({
        "code": code, "k": k, "spec": spec, "label": spec_label(spec),
        "start_ts": int(last["ts"]), "start_price": float(last["c"]),
        "source": source, "note": note,
    })
    return store.anchor(anchor_id)


def brief_text(store) -> str:
    parts = []
    for stock in store.stocks(monitored_only=True)[:20]:
        hint = dashboard_hint(store, stock["code"])
        rows = store.candles(stock["code"], "1d")[-21:]
        change = None
        if len(rows) > 1 and rows[0]["c"]:
            change = rows[-1]["c"] / rows[0]["c"] - 1
        parts.append(
            f"{stock['code']} {stock.get('name') or ''}：收盘 {rows[-1]['c'] if rows else '无'}，"
            f"20 根涨跌 {'无' if change is None else f'{change * 100:.1f}%'}，"
            f"走势 {hint.get('state_name') or '未算'}，更贴的策略 {hint.get('strategy_name') or '无'}，"
            f"最近信号 {hint.get('signal')}，{'持仓' if stock.get('holding') else '未持仓'}"
        )
    return "\n".join(parts) or "还没有监控中的股票。"


def library() -> dict:
    return {
        "disclaimer": DISCLAIMER,
        "indicators": DOCS,
        "lines": LINE_DOCS,
        "filters": FILTERS,
        "strategies": [item.public() for item in STRATEGIES],
        "plan_count": len(all_specs()),
        "states": [
            {"id": "up", "name": "上涨趋势", "rule": "ADX 高于 25，收盘在 20 和 60 均线之上，并且高低点都在抬高"},
            {"id": "down", "name": "下跌趋势", "rule": "ADX 高于 25，收盘在两条均线之下，并且高低点都在降低"},
            {"id": "range", "name": "震荡", "rule": "ADX 低于 20"},
            {"id": "squeeze", "name": "收口", "rule": "布林带宽处于近 6 个月最低的 20%"},
        ],
    }


def _latest_signal(store, code: str, strategy_id: str, params: dict) -> str:
    strategy = BY_ID.get(strategy_id)
    if strategy is None:
        return "观望"
    rows = store.candles(code, "1d")[-160:]
    if len(rows) < 40:
        return "等待数据"
    key = (code, strategy_id, int(rows[-1]["ts"]), json.dumps(params, sort_keys=True))
    if key in _SIGNAL:
        return _SIGNAL[key]
    signal = strategy.signal(_frame(rows), params or None)
    value = int(signal.iloc[-2]) if len(signal) > 1 else 0
    text = {1: "买入", -1: "卖出"}.get(value, "观望")
    _SIGNAL[key] = text
    return text


def dashboard_hint(store, code: str) -> dict:
    fit = store.fit(code, "1d")
    state = LAST_STATE.get((code, "1d"), "")
    scoped = [row for row in fit if row["state"] == state and (row.get("n_trades") or 0) >= 5] if state else []
    pool = [row for row in scoped if not row.get("too_few")] or scoped
    if not pool:
        pool = [row for row in fit if row["state"] == "ALL" and not row.get("too_few")]
    if not pool:
        pool = [row for row in fit if row["state"] == "ALL"]
    if not pool:
        return {"state": state, "state_name": STATE_NAME.get(state, ""), "strategy": None, "signal": "等待数据"}
    pool.sort(key=lambda row: row["pick_score"] if row.get("pick_score") is not None else -1e9, reverse=True)
    best = pool[0]
    params = {}
    if best.get("params"):
        try:
            params = json.loads(best["params"])
        except json.JSONDecodeError:
            params = {}
    sid = best["strategy"]
    return {
        "state": state,
        "state_name": STATE_NAME.get(state, ""),
        "strategy": sid,
        "strategy_name": BY_ID[sid].name if sid in BY_ID else sid,
        "expectancy": best.get("expectancy"),
        "too_few": bool(best.get("too_few")),
        "sample": best.get("sample"),
        "signal": _latest_signal(store, code, sid, params),
    }


def session_name(value: str | None) -> str:
    if not value:
        return ""
    return SESSION_NAME.get(str(value), str(value))


TYPE_NAME = {
    "STOCK": "股票", "ETF": "ETF", "WARRANT": "涡轮", "DRVT": "期权", "IDX": "指数",
    "BOND": "债券", "FUTURE": "期货", "CRYPTO": "加密", "BWRT": "牛熊证", "TRUST": "基金",
}


def asset_kind(stock_type: str | None) -> str:
    value = str(stock_type or "")
    if value in ("STOCK", "ETF", "TRUST"):
        return "stock"
    if value in ("DRVT",):
        return "option"
    if value == "IDX":
        return "index"
    return "other"


MARKET_NAME = {"HK": "港股", "US": "美股", "SH": "A股", "SZ": "A股", "SG": "新加坡", "JP": "日本"}


def _guess_type(code: str, name: str, stock_type) -> str | None:
    if stock_type:
        return str(stock_type)
    label = f"{code} {name}".upper()
    if "CALL" in label or "PUT" in label or re.search(r"\d{6}[CP]\d", code.upper()):
        return "DRVT"
    return "STOCK"


def normalize_watchlist(groups: list[dict], store) -> list[dict]:
    """Custom groups as the user named them, plus 全部 / 持仓 / 已监控.

    Futu's system groups (港股/美股/…) repeat the same stocks, so market and type
    are filter chips. Stocks saved on this machine (a position, or one already
    monitored) stay visible even when they are not in a Futu group."""
    known = {row["code"]: row for row in store.stocks()}
    every: dict[str, dict] = {}

    def item(stock: dict) -> dict:
        code = stock["code"]
        meta = known.get(code) or {}
        market = code.split(".")[0] if "." in code else ""
        stock_type = _guess_type(code, stock.get("name") or meta.get("name") or "", stock.get("stock_type"))
        kind = asset_kind(stock_type)
        return {
            "code": code,
            "name": stock.get("name") or meta.get("name") or code,
            "lot_size": stock.get("lot_size") or meta.get("lot_size") or 0,
            "stock_type": stock_type,
            "type_name": TYPE_NAME.get(str(stock_type), str(stock_type or "其他")),
            "kind": kind,
            "market": market,
            "market_name": MARKET_NAME.get(market, market),
            "monitored": bool(meta.get("monitored")),
            "holding": bool(meta.get("holding")),
            "downloaded": bool(meta.get("last_update")),
        }

    custom = []
    for group in groups:
        seen = set()
        stocks = []
        for stock in group.get("stocks") or []:
            code = stock.get("code")
            if not code or code in seen:
                continue
            seen.add(code)
            row = item(stock)
            stocks.append(row)
            every.setdefault(code, row)
        if stocks and group.get("group_type") == "CUSTOM":
            custom.append(_group(group.get("group_name") or "未命名", stocks, True))
    for row in store.stocks():
        if row["code"] in every:
            continue
        if row.get("holding") or row.get("monitored") or row.get("last_update"):
            every[row["code"]] = item({"code": row["code"], "name": row.get("name"), "lot_size": row.get("lot_size")})
    custom.sort(key=lambda group: -group["count"])
    ordered = sorted(every.values(), key=lambda s: (s["market"], s["code"]))
    out = []
    if ordered:
        out.append(_group("全部", ordered, False))
    held = [row for row in ordered if row["holding"]]
    if held:
        out.append(_group("持仓", held, False))
    monitored = [row for row in ordered if row["monitored"]]
    if monitored:
        out.append(_group("已监控", monitored, False))
    return out + custom


def _group(name: str, stocks: list[dict], custom: bool) -> dict:
    return {
        "group_name": name,
        "custom": custom,
        "count": len(stocks),
        "monitored": sum(1 for stock in stocks if stock["monitored"]),
        "stocks": stocks,
    }


def progress(store, updater_status: dict) -> dict:
    job = updater_status.get("job") or {}
    blocked = set(updater_status.get("blocked") or [])
    items = []
    total_steps = 0.0
    done_steps = 0.0
    for stock in store.stocks(monitored_only=True):
        code = stock["code"]
        day = store.bounds(code, "1d")
        minute = store.bounds(code, "1m")
        if job.get("code") == code and job.get("phase") in ("1d", "1m", "backfill", "cover"):
            status = "downloading"
            part = {"1d": 0.2, "cover": 0.4, "1m": 0.7, "backfill": 0.85}.get(job["phase"], 0.5)
        elif stock.get("last_update") and (day.get("n") or minute.get("n")):
            status = "done"
            part = 1.0
        elif code in blocked:
            status = "error"
            part = 0.0
        else:
            status = "waiting"
            part = 0.0
        total_steps += 1
        done_steps += part
        items.append({
            "code": code,
            "name": stock.get("name") or code,
            "status": status,
            "phase": job.get("phase") if job.get("code") == code else None,
            "rows": job.get("rows") if job.get("code") == code else None,
            "rate": job.get("rate") if job.get("code") == code else None,
            "bars_1d": day.get("n") or 0,
            "bars_1m": minute.get("n") or 0,
            "first_1d": date_str(day["first"]) if day.get("first") else None,
            "last_1d": date_str(day["last"]) if day.get("last") else None,
            "first_1m": date_str(minute["first"]) if minute.get("first") else None,
            "last_1m": date_str(minute["last"]) if minute.get("last") else None,
            "backfilled": bool(stock.get("backfilled_1m")),
            "backfilling": job.get("code") == code and job.get("phase") == "backfill",
            "last_update": stock.get("last_update"),
        })
    order = {"downloading": 0, "waiting": 1, "error": 2, "done": 3}
    items.sort(key=lambda item: (order[item["status"]], item["code"]))
    done = sum(1 for item in items if item["status"] == "done")
    return {
        "total": len(items),
        "done": done,
        "percent": (done_steps / total_steps) if total_steps else 1.0,
        "active": job or None,
        "task": updater_status.get("task") or "",
        "error": updater_status.get("last_error") or "",
        "last_ok": updater_status.get("last_ok"),
        "items": items,
    }


def normalize_code(text: str) -> str | None:
    value = (text or "").strip().upper().replace(" ", "")
    if not value:
        return None
    if re.match(r"^(HK|US|SH|SZ|SG|JP)\.[A-Z0-9.\-]+$", value):
        return value
    if re.match(r"^\d{1,5}$", value):
        return f"HK.{value.zfill(5)}"
    if re.match(r"^\d{6}$", value):
        return f"SH.{value}" if value.startswith(("6", "9")) else f"SZ.{value}"
    if re.match(r"^[A-Z][A-Z.\-]{0,6}$", value):
        return f"US.{value}"
    return None


_TREND_KEYS = ("stack", "rising", "above", "recent", "liquid")


def choose_scan(rows: list[dict]) -> dict:
    """Trends first. If none are underway, the closest setups that might become one."""
    active = [row for row in rows if row.get("status") in ("match", "hold", "near")]
    later = []
    if not active:
        ranked = []
        for row in rows:
            checks = row.get("checks") or []
            ok = [item for item in checks if item.get("id") in _TREND_KEYS and item.get("ok")]
            if len(ok) < 2:
                continue
            missing = [item["text"] for item in checks if item.get("id") in _TREND_KEYS and not item.get("ok")]
            ranked.append({**row, "trend_n": len(ok), "missing": missing})
        ranked.sort(key=lambda row: (-row["trend_n"], row.get("code") or ""))
        later = ranked[:8]
    return {"active": active, "later": later}


def daily_scan(store) -> dict:
    packed = screen_pullback(store)
    picked = choose_scan(packed["rows"])
    dates = [row.get("date") for row in packed["rows"] if row.get("date")]
    if picked["active"]:
        headline = "这些股票的日线已经走出强势结构。"
    elif picked["later"]:
        headline = "今天没有已经成形的趋势。下面是最接近的，缺的条件补上之后才可能变成趋势。"
    else:
        headline = "监控里的日线都还看不出这种趋势，也没有接近的。"
    return {
        "note": packed["note"],
        "headline": headline,
        "scanned": len(packed["rows"]),
        "as_of": max(dates) if dates else None,
        "active": picked["active"],
        "later": picked["later"],
    }


def screen_pullback(store, code: str = "") -> dict:
    """Which local stocks currently pass the daily pullback checklist."""
    from .strategies import pullback_read

    chosen = {row["code"]: row for row in store.stocks(monitored_only=True)}
    if code and code not in chosen:
        extra = store.stock(code)
        if extra:
            chosen[code] = extra
    rows = []
    for meta in chosen.values():
        candles = store.candles(meta["code"], "1d")
        item = {"code": meta["code"], "name": meta.get("name") or meta["code"], "bars": len(candles)}
        if len(candles) < 80:
            item.update(status="no", status_name="日K不够", checks=[], price=None, adr=None)
        else:
            item.update(pullback_read(_frame(candles[-900:])))
        rows.append(item)
    order = {"match": 0, "hold": 1, "near": 2, "no": 3}
    rows.sort(key=lambda row: (order.get(row["status"], 9), row["code"]))
    return {
        "note": "日线简化版：9/21/50 均线向上，突破后第一次站回 9 日均线才买，收盘跌破 9 日均线卖。没有盘中进场、锚定 VWAP 和题材过滤。",
        "rows": rows,
    }


def search_local(query: str, watch: list[dict], store, limit: int = 20) -> list[dict]:
    text = (query or "").strip().lower()
    if not text:
        return []
    found: dict[str, dict] = {}
    for row in store.stocks():
        if text in row["code"].lower() or text in (row.get("name") or "").lower():
            found[row["code"]] = {
                "code": row["code"], "name": row.get("name") or row["code"],
                "monitored": bool(row.get("monitored")), "source": "本地",
            }
    for group in watch:
        for stock in group.get("stocks") or []:
            if stock["code"] in found:
                continue
            if text in stock["code"].lower() or text in (stock.get("name") or "").lower():
                found[stock["code"]] = {
                    "code": stock["code"], "name": stock.get("name") or stock["code"],
                    "monitored": bool(stock.get("monitored")), "source": group["group_name"],
                }
    return list(found.values())[:limit]

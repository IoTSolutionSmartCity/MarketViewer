"""Pattern lab: run every plan on one stock and rank them.

Plans are ranked on the earlier 70% of the bars and then judged on the later
30%, so a plan that only fits the past by chance shows up as "后段失效".
Strategy settings use the defaults, so all plans are compared on equal terms.
"""

from __future__ import annotations

from collections import Counter

import numpy as np
import pandas as pd

from .backtest import DISCLAIMER, run_backtest
from .indicators import atr as atr_fn
from .plans import (
    FILTERS,
    KIND_NAME,
    SignalBook,
    all_specs,
    spec_id,
    spec_kind,
    spec_label,
)
from .states import STATE_NAME, annotate
from .strategies import BY_ID

MIN_TRAIN_TRADES = 3


def _brief(stats: dict) -> dict:
    return {
        "ret": stats.get("ret"),
        "n": stats.get("n"),
        "win_rate": stats.get("win_rate"),
        "expectancy": stats.get("expectancy"),
        "max_dd": stats.get("max_dd"),
        "payoff": stats.get("payoff"),
    }


def _hold_return(frame: pd.DataFrame, start: int, end: int) -> float | None:
    if end - start < 2:
        return None
    first = float(frame["o"].iloc[start + 1]) if start + 1 < end else float(frame["c"].iloc[start])
    last = float(frame["c"].iloc[end - 1])
    if first <= 0:
        return None
    return last / first - 1


def _score(stats: dict) -> float:
    if (stats.get("n") or 0) < MIN_TRAIN_TRADES or stats.get("ret") is None:
        return -1e9
    ret = float(stats["ret"])
    drop = float(stats.get("max_dd") or 0)
    return ret - 0.5 * drop


def mirrored(frame: pd.DataFrame) -> pd.DataFrame:
    """Prices turned upside down, so a rule that buys strength here sells weakness on the real chart."""
    scale = float(frame["c"].iloc[0]) ** 2
    out = frame.copy()
    out["o"] = scale / frame["o"].astype(float)
    out["h"] = scale / frame["l"].astype(float)
    out["l"] = scale / frame["h"].astype(float)
    out["c"] = scale / frame["c"].astype(float)
    return out


def run_lab(frame: pd.DataFrame, code: str, costs: dict, lot: int = 0, cash: float = 100_000,
            short: bool = False) -> dict:
    frame = frame.reset_index(drop=True)
    n = len(frame)
    split = int(n * 0.7)
    noted = annotate(frame)
    states = noted["states"]
    book = SignalBook(mirrored(frame)) if short else SignalBook(frame, states)
    atr_full = atr_fn(frame["h"].astype(float), frame["l"].astype(float), frame["c"].astype(float), 14)
    train_frame = frame.iloc[:split].reset_index(drop=True)
    train_states = states[:split]
    train_atr = atr_full.iloc[:split].reset_index(drop=True)

    rows = []
    for spec in all_specs():
        signal = book.build(spec)
        train = run_backtest(
            train_frame, signal[:split], code, costs, train_states, cash,
            lot_size=lot, atr=train_atr, keep_curve=False, full=True, short=short,
        )
        test = run_backtest(
            frame, signal, code, costs, states, cash, start=split,
            lot_size=lot, atr=atr_full, keep_curve=False, full=True, short=short,
        )
        rows.append({
            "id": spec_id(spec),
            "spec": spec,
            "kind": spec_kind(spec),
            "kind_name": KIND_NAME[spec_kind(spec)],
            "label": spec_label(spec),
            "train": _brief(train["stats"]),
            "test": _brief(test["stats"]),
            "score": _score(train["stats"]),
            "_test_trades": test["trades"],
        })

    hold_train = _hold_return(frame, 0, split)
    hold_test = _hold_return(frame, split, n)
    for row in rows:
        test_ret = row["test"]["ret"]
        row["holds"] = bool(
            row["score"] > -1e9
            and test_ret is not None
            and test_ret > 0
            and (row["test"]["n"] or 0) >= 1
        )
        row["beats_hold"] = bool(test_ret is not None and hold_test is not None and test_ret > hold_test)

    ranked = sorted(rows, key=lambda row: row["score"], reverse=True)
    singles = [row for row in rows if row["kind"] == "single"]
    singles.sort(key=lambda row: row["score"], reverse=True)

    single_states = {}
    for row in singles:
        grouped: dict[str, list[float]] = {}
        for trade in row["_test_trades"]:
            grouped.setdefault(trade["state"], []).append(trade["pnl_pct"])
        single_states[row["id"]] = {
            state: {"n": len(values), "avg": float(np.mean(values))}
            for state, values in grouped.items()
        }

    share = Counter(states)
    state_share = {
        key: share.get(key, 0) / n for key in ("up", "down", "range", "squeeze", "neutral")
    }
    patterns = _patterns(rows, singles, state_share, hold_test)
    if short:
        patterns.insert(0, "这是做空的结果。每个方案都反过来用：原来「转强时买入、转弱时卖出」，这里是「转弱时卖空、转强时买回」。")
    best = next((row for row in ranked if row["holds"]), ranked[0] if ranked else None)

    for row in rows:
        row.pop("_test_trades", None)
    return {
        "disclaimer": DISCLAIMER,
        "short": short,
        "n": n,
        "split_index": split,
        "split_ts": int(frame["ts"].iloc[split]) if split < n else None,
        "first_ts": int(frame["ts"].iloc[0]),
        "last_ts": int(frame["ts"].iloc[-1]),
        "hold": {"train": hold_train, "test": hold_test},
        "ranking": [_public(row) for row in ranked],
        "singles": [_public(row) for row in singles],
        "single_states": single_states,
        "state_share": state_share,
        "patterns": patterns,
        "best": _public(best) if best else None,
        "turns": noted["turns"],
        "states": states,
        "counts": dict(Counter(row["kind"] for row in rows)),
    }


def choose_applied(ranking: list[dict]) -> dict | None:
    """Best plan on the first 70% that still made money and beat holding on the last 30%."""
    for row in ranking:
        if row.get("holds") and row.get("beats_hold"):
            return row
    return None


def _public(row: dict) -> dict:
    return {key: value for key, value in row.items() if not key.startswith("_")}


def _pct(value) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.1f}%"


def _patterns(rows, singles, state_share, hold_test) -> list[str]:
    lines = []
    dominant = max(("up", "down", "range", "squeeze"), key=lambda key: state_share.get(key, 0))
    parts = "，".join(
        f"{STATE_NAME[key]} {state_share.get(key, 0) * 100:.0f}%" for key in ("up", "down", "range", "squeeze", "neutral")
    )
    lines.append(f"这段历史最多的是「{STATE_NAME[dominant]}」。K线构成：{parts}。")
    if state_share.get("range", 0) > state_share.get("up", 0) + state_share.get("down", 0):
        lines.append("震荡多于趋势：回归类策略（布林、RSI、KDJ）通常更贴这类股票，趋势类会被来回打脸。")
    else:
        lines.append("趋势多于震荡：趋势类策略（均线、MACD、海龟）通常更贴，回归类会过早卖出。")

    valid_singles = [row for row in singles if row["score"] > -1e9]
    if valid_singles:
        top = valid_singles[0]
        lines.append(
            f"单独用一个策略时，前 70% 最好的是 {top['label']}（{_pct(top['train']['ret'])}），"
            f"放到后 30% 是 {_pct(top['test']['ret'])}。"
        )

    by_id = {row["id"]: row for row in rows}
    for fid, meta in FILTERS.items():
        better = 0
        compared = 0
        for single in singles:
            filtered = by_id.get(f"{single['id']}+f:{fid}")
            if not filtered or single["test"]["ret"] is None or filtered["test"]["ret"] is None:
                continue
            if (single["test"]["n"] or 0) == 0 and (filtered["test"]["n"] or 0) == 0:
                continue
            compared += 1
            if filtered["test"]["ret"] > single["test"]["ret"]:
                better += 1
        if compared >= 3 and better / compared >= 0.6:
            lines.append(
                f"加上「{meta['name']}」后，{compared} 个策略里有 {better} 个在后 30% 表现更好：{meta['why']}"
            )

    backups = [row for row in rows if row["kind"] == "backup" and row["holds"]]
    backups.sort(key=lambda row: row["score"], reverse=True)
    if backups:
        row = backups[0]
        lines.append(f"进出场搭配里最好的是 {row['label']}，后 30% 是 {_pct(row['test']['ret'])}。")
    regimes = [row for row in rows if row["kind"] == "regime" and row["holds"]]
    regimes.sort(key=lambda row: row["score"], reverse=True)
    if regimes:
        row = regimes[0]
        lines.append(f"按走势切换时最好的是 {row['label']}，后 30% 是 {_pct(row['test']['ret'])}。")

    if hold_test is not None:
        beat = sum(1 for row in rows if row["beats_hold"])
        lines.append(
            f"后 30% 里直接买入持有是 {_pct(hold_test)}；{len(rows)} 个方案中有 {beat} 个跑赢它。"
        )
    holding = sum(1 for row in rows if row["holds"])
    lines.append(f"前段选出、后段依然赚钱的方案有 {holding} 个。只在前段好看的方案，不要用。")
    return lines


def plan_detail(frame: pd.DataFrame, spec: dict, code: str, costs: dict, lot: int = 0,
                cash: float = 100_000, states: list[str] | None = None, short: bool = False) -> dict:
    frame = frame.reset_index(drop=True)
    n = len(frame)
    split = int(n * 0.7)
    if states is None:
        states = annotate(frame)["states"]
    book = SignalBook(mirrored(frame)) if short else SignalBook(frame, states)
    signal = book.build(spec)
    atr_full = atr_fn(frame["h"].astype(float), frame["l"].astype(float), frame["c"].astype(float), 14)
    full = run_backtest(frame, signal, code, costs, states, cash, lot_size=lot, atr=atr_full, full=True, short=short)
    first = float(frame["o"].iloc[1]) if n > 1 else float(frame["c"].iloc[0])
    hold_curve = [
        {"time": int(frame["ts"].iloc[i]), "value": cash * float(frame["c"].iloc[i]) / first}
        for i in range(n)
    ] if first > 0 else []
    markers = []
    enter, leave = ("short", "cover") if short else ("buy", "sell")
    for trade in full["trades"]:
        markers.append({"time": trade["entry_ts"], "side": enter, "pnl": trade["pnl_pct"]})
        markers.append({"time": trade["exit_ts"], "side": leave, "pnl": trade["pnl_pct"]})
    if full.get("open"):
        markers.append({"time": full["open"]["entry_ts"], "side": enter, "pnl": None})
    return {
        "id": spec_id(spec),
        "spec": spec,
        "label": spec_label(spec),
        "kind_name": KIND_NAME[spec_kind(spec)],
        "trades": full["trades"],
        "open": full.get("open"),
        "equity": full["equity"],
        "hold": hold_curve,
        "markers": markers,
        "split_ts": int(frame["ts"].iloc[split]) if split < n else None,
        "stats": _brief(full["stats"]),
        "names": {sid: BY_ID[sid].name for sid in BY_ID},
    }

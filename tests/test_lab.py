import time

import numpy as np
import pandas as pd

from app.config import DEFAULTS
from app.lab import choose_applied, mirrored, plan_detail, run_lab
from app.plans import SignalBook, all_specs, spec_id, validate
from app.prompt import build_prompt, parse_strategy
from app.service import anchor_perf, make_anchor, normalize_code
from app.store import Store

COSTS = DEFAULTS["costs"]


def _rows(n=900, seed=3):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.015, n)))
    opens = np.r_[close[0], close[:-1]] * (1 + rng.normal(0, 0.003, n))
    high = np.maximum(opens, close) * (1 + np.abs(rng.normal(0, 0.006, n)))
    low = np.minimum(opens, close) * (1 - np.abs(rng.normal(0, 0.006, n)))
    return [
        {"ts": 1_600_000_000 + i * 86400, "o": float(opens[i]), "h": float(high[i]), "l": float(low[i]),
         "c": float(close[i]), "v": float(rng.integers(1e5, 5e5)), "turnover_rate": 0.1}
        for i in range(n)
    ]


def test_plans_cover_singles_filters_backups_and_regimes():
    specs = all_specs()
    ids = {spec_id(spec) for spec in specs}
    assert len(ids) == len(specs)
    assert "ma_cross" in ids
    assert any("+f:ma200" in item for item in ids)
    assert any("+exit:" in item for item in ids)
    assert any(item.startswith("regime:") for item in ids)
    assert validate("turtle") == {"entry": "turtle"}


def test_filter_only_blocks_buys():
    frame = pd.DataFrame(_rows(400))
    book = SignalBook(frame)
    plain = book.build({"entry": "ma_cross"})
    filtered = book.build({"entry": "ma_cross", "filter": "ma200"})
    assert np.all(filtered[plain == -1] == -1)
    assert np.sum(filtered == 1) < np.sum(plain == 1)


def test_lab_ranks_on_the_first_part_and_is_fast():
    frame = pd.DataFrame(_rows(900))
    started = time.time()
    result = run_lab(frame, "US.TEST", COSTS)
    assert time.time() - started < 30
    assert result["split_index"] == int(900 * 0.7)
    scores = [row["score"] for row in result["ranking"]]
    assert scores == sorted(scores, reverse=True)
    assert result["patterns"]
    assert result["best"] is not None


def test_anchor_tracks_from_its_start(tmp_path):
    store = Store(tmp_path / "m.db")
    rows = _rows(300)
    store.upsert_stock("US.TEST", "Test", 1, 1)
    store.upsert_candles("US.TEST", "1d", rows[:250])
    anchor = make_anchor(store, "US.TEST", "1d", {"entry": "ma_cross"}, "manual")
    waiting = anchor_perf(store, anchor, COSTS)
    assert waiting["bars"] == 0
    store.upsert_candles("US.TEST", "1d", rows[250:])
    perf = anchor_perf(store, anchor, COSTS)
    assert perf["bars"] == 50
    assert perf["entry_price"] == rows[250]["o"]
    expected = rows[-1]["c"] / rows[250]["o"] - 1
    assert abs(perf["hold"] - expected) < 1e-9


def test_prompt_has_data_rules_and_format(tmp_path):
    store = Store(tmp_path / "m.db")
    store.upsert_stock("US.TEST", "Test", 1, 1)
    store.upsert_candles("US.TEST", "1d", _rows(300))
    prompt = build_prompt(store, "US.TEST", "1d")
    assert prompt["ok"]
    for part in ("【资料】", "【指标快照】", "【可选策略】", "【输出格式】", "推荐策略ID"):
        assert part in prompt["full"]
    assert parse_strategy("推荐策略ID：turtle\n理由", prompt["allowed"]) == "turtle"
    assert parse_strategy("推荐策略ID: wait", prompt["allowed"]) == "wait"
    assert normalize_code("700") == "HK.00700"
    assert normalize_code("aapl") == "US.AAPL"


def test_applied_plan_must_make_money_and_beat_holding():
    ranking = [
        {"id": "a", "holds": True, "beats_hold": False},
        {"id": "b", "holds": False, "beats_hold": True},
        {"id": "c", "holds": True, "beats_hold": True},
    ]
    assert choose_applied(ranking)["id"] == "c"
    assert choose_applied([{"id": "a", "holds": True, "beats_hold": False}]) is None


def test_short_lab_uses_the_mirrored_rule_and_marks_short_trades():
    frame = pd.DataFrame(_rows(600))
    flipped = mirrored(frame)
    assert (flipped["h"] >= flipped["l"]).all()
    assert abs(flipped["c"].iloc[0] - frame["c"].iloc[0]) < 1e-9
    long_signal = SignalBook(frame).build({"entry": "ma_cross"})
    short_signal = SignalBook(flipped).build({"entry": "ma_cross"})
    assert np.array_equal(short_signal, -long_signal)
    result = run_lab(frame, "US.TEST", COSTS, short=True)
    assert result["short"] is True
    assert len(result["ranking"]) == len(all_specs())
    detail = plan_detail(frame, {"entry": "ma_cross"}, "US.TEST", COSTS, short=True)
    assert {mark["side"] for mark in detail["markers"]} <= {"short", "cover"}
    assert detail["trades"]

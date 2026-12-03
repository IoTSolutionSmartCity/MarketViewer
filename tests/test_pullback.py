import numpy as np
import pandas as pd

from app.plans import all_specs
from app.states import annotate
from app.strategies import BY_ID, pullback_read, pullback_series


def _bars(closes, spread):
    closes = np.asarray(closes, dtype=float)
    return pd.DataFrame({
        "ts": np.arange(len(closes)) * 86400 + 1_700_000_000,
        "o": closes,
        "h": closes + spread,
        "l": closes - spread,
        "c": closes,
        "v": np.full(len(closes), 1_000_000.0),
    })


def test_pullback_buys_only_after_a_breakout_and_skips_quiet_stocks():
    closes = 50 + np.arange(160) * 0.35
    closes[120] += 6
    series = pullback_series(_bars(closes, spread=2.2))
    buys = np.flatnonzero(series["buy"].to_numpy())
    assert len(buys) >= 1
    broke = series["broke"].to_numpy()
    for i in buys:
        assert series["e9"].iloc[i] < closes[i]
        assert not broke[i]
        assert broke[:i].any()
    quiet = pullback_series(_bars(closes, spread=0.05))
    assert not quiet["buy"].any()


def test_pullback_read_names_the_failed_checks():
    flat = _bars(np.full(100, 20.0), spread=0.05)
    report = pullback_read(flat)
    assert report["status"] == "no"
    failed = [item["id"] for item in report["checks"] if not item["ok"]]
    assert "liquid" in failed
    assert "stack" in failed


def test_pullback_stays_out_of_the_combination_lab():
    specs = [spec for spec in all_specs() if "ema_pullback" in str(spec)]
    assert specs == [{"entry": "ema_pullback"}]
    assert BY_ID["ema_pullback"].solo


def test_turns_explain_themselves_with_prices():
    rng = np.random.default_rng(3)
    closes = 100 + np.cumsum(rng.normal(0, 1.2, 180))
    frame = _bars(closes, spread=0.4)
    turns = annotate(frame)["turns"]
    assert turns
    assert all(turn.get("why") and any(ch.isdigit() for ch in turn["why"]) for turn in turns)

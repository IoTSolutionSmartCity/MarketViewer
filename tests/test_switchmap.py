import numpy as np
import pandas as pd

from app.config import DEFAULTS
from app.plans import SignalBook, validate
from app.states import confirm_states, settled_states
from app.switchmap import assign_plans, bar_pnl, compound, position_from_signal, switch_map

COSTS = DEFAULTS["costs"]


def _frame(n=700, seed=5):
    rng = np.random.default_rng(seed)
    drift = np.repeat([0.003, -0.002, 0.0, 0.002, 0.0, -0.003, 0.003], n // 7 + 1)[:n]
    close = 100 * np.exp(np.cumsum(drift + rng.normal(0, 0.015, n)))
    open_ = np.r_[close[0], close[:-1]] * (1 + rng.normal(0, 0.003, n))
    return pd.DataFrame({
        "ts": 1_600_000_000 + np.arange(n) * 86400, "o": open_,
        "h": np.maximum(open_, close) * 1.006, "l": np.minimum(open_, close) * 0.994,
        "c": close, "v": rng.integers(1e5, 5e5, n).astype(float),
    })


def test_position_fills_on_the_next_bar():
    signal = np.array([0, 1, 0, 0, -1, 0])
    assert position_from_signal(signal).tolist() == [0, 0, 1, 1, 1, 0]


def test_bar_pnl_earns_the_holding_day_and_charges_entry():
    open_ = np.array([10.0, 10.0, 10.0, 11.0])
    close = np.array([10.0, 10.0, 12.0, 11.0])
    pos = np.array([0.0, 0.0, 1.0, 0.0])
    pnl = bar_pnl(open_, close, pos, cost=0.01)
    assert abs(pnl[2] - (12 / 10 - 1 - 0.01)) < 1e-9
    assert abs(pnl[3] - (11 / 12 - 1 - 0.01)) < 1e-9
    assert pnl[0] == 0 and pnl[1] == 0


def test_losing_state_stays_in_cash():
    states = ["up"] * 25 + ["down"] * 25
    up = np.array([0.01] * 25 + [-0.02] * 25)
    down = np.array([-0.01] * 25 + [-0.01] * 25)
    choice = assign_plans(states, {"up_plan": up, "down_plan": down}, split=50)
    assert choice["up"] == "up_plan"
    assert choice["down"] == "cash"


def test_a_state_counts_only_after_three_closes():
    raw = ["up", "up", "range", "up", "range", "range", "range", "up"]
    assert confirm_states(raw, 3) == ["up", "up", "up", "up", "up", "up", "range", "range"]
    unclear = ["up", "neutral", "neutral", "range", "neutral", "range", "neutral"]
    assert settled_states(unclear, 3) == ["up", "up", "up", "up", "up", "range", "range"]


def test_plan_needs_gains_in_both_halves():
    states = ["up"] * 40
    lucky = np.array([0.05] * 20 + [-0.01] * 20)
    steady = np.array([0.01] * 40)
    assert assign_plans(states, {"lucky": lucky, "steady": steady}, split=40)["up"] == "steady"
    assert assign_plans(states, {"lucky": lucky}, split=40)["up"] == "cash"


def test_switch_map_is_scored_only_on_later_bars_and_gives_a_tradable_plan():
    frame = _frame()
    result = switch_map(frame, "US.TEST", COSTS)
    assert not result["empty"]
    check = result["check"]
    assert check["bars"] == len(frame) - len(frame) // 2
    assert check["verified"] == (
        check["map_ret"] > 0 and check["map_ret"] > check["hold_ret"] and check["dd_max"] <= check["hold_dd"])
    assert set(result["spec"]["map"]) == {"up", "down", "range", "squeeze", "neutral"}
    assert validate(result["spec"]) == result["spec"]
    assert result["now"]["action"] in ("buy", "sell", "hold", "flat")
    assert sum(len(item["checks"]) for item in result["watch"]) >= 5


def test_switching_plan_never_uses_later_bars():
    frame = _frame()
    spec = switch_map(frame, "US.TEST", COSTS)["spec"]
    whole = SignalBook(frame).build(spec)
    for cut in (400, 555, 699):
        part = SignalBook(frame.iloc[:cut].reset_index(drop=True)).build(spec)
        assert part.tolist() == whole[:cut].tolist()
    held = position_from_signal(whole)
    assert set(np.unique(held)) <= {0.0, 1.0}


def test_short_bars_follow_a_fixed_number_of_shares():
    open_ = np.array([10.0, 10.0, 8.0, 6.0])
    close = np.array([10.0, 9.0, 7.0, 6.0])
    pos = np.array([0.0, -1.0, -1.0, 0.0])
    assert abs(compound(bar_pnl(open_, close, pos, cost=0.0)) - 0.4) < 1e-9
    fee = np.full(4, 0.01)
    assert abs(compound(bar_pnl(open_, close, pos, 0.0, fee)) - compound(bar_pnl(open_, close, pos, 0.0))) > 0.02
    rising = bar_pnl(np.array([10.0, 10.0, 20.0]), np.array([10.0, 15.0, 20.0]), np.array([0.0, -1.0, 0.0]), 0.0)
    assert abs(compound(rising) + 1.0) < 0.02


def test_short_plans_join_only_when_a_borrow_rate_is_given():
    rng = np.random.default_rng(11)
    n = 700
    drift = np.repeat([-0.004, 0.003, -0.004, 0.0, -0.004, 0.003, -0.004], n // 7 + 1)[:n]
    close = 100 * np.exp(np.cumsum(drift + rng.normal(0, 0.012, n)))
    open_ = np.r_[close[0], close[:-1]]
    frame = pd.DataFrame({
        "ts": 1_600_000_000 + np.arange(n) * 86400, "o": open_,
        "h": np.maximum(open_, close) * 1.005, "l": np.minimum(open_, close) * 0.995,
        "c": close, "v": np.full(n, 1e6),
    })
    plain = switch_map(frame, "US.TEST", COSTS)
    assert plain["shorts"] is False
    assert not any(pid.startswith("short:") for pid in plain["spec"]["map"].values())
    both = switch_map(frame, "US.TEST", COSTS, borrow_rate=0.05)
    assert both["shorts"] is True
    assert any(pid.startswith("short:") for pid in both["spec"]["map"].values())
    assert both["now"]["action"] in ("buy", "sell", "hold", "flat", "short", "cover", "hold_short")
    assert validate(both["spec"]) == both["spec"]
    whole = SignalBook(frame).build(both["spec"])
    assert set(np.unique(whole)) <= {-1, 0, 1, 2}
    part = SignalBook(frame.iloc[:500].reset_index(drop=True)).build(both["spec"])
    assert part.tolist() == whole[:500].tolist()

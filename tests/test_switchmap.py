import numpy as np

from app.switchmap import assign_plans, bar_pnl, compound, position_from_signal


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

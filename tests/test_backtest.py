import numpy as np
import pandas as pd

from app.backtest import evaluate, run_backtest, trade_cost
from app.strategies import get_strategy

COSTS = {
    "hk_commission_rate": 0.0003,
    "hk_min_commission": 3.0,
    "hk_platform": 15.0,
    "hk_stamp_rate": 0.001,
    "hk_slippage_bps": 5,
    "us_per_share": 0.0049,
    "us_min": 0.99,
    "us_platform_per_share": 0.005,
    "us_slippage_bps": 5,
    "other_rate": 0.001,
    "other_slippage_bps": 10,
}


def _frame(opens, closes=None):
    closes = closes or opens
    return pd.DataFrame({
        "ts": [1_700_000_000 + i * 86400 for i in range(len(opens))],
        "o": opens,
        "h": [max(o, c) + 1 for o, c in zip(opens, closes)],
        "l": [min(o, c) - 1 for o, c in zip(opens, closes)],
        "c": closes,
        "v": [1000] * len(opens),
        "turnover_rate": [0.1] * len(opens),
    })


def test_signal_fills_at_the_next_open():
    frame = _frame([10, 11, 12, 13, 14])
    signal = pd.Series([1, 0, 0, -1, 0])
    result = run_backtest(frame, signal, "US.TEST", COSTS, ["neutral"] * 5, cash=10_000)
    trade = result["trades"][0]
    assert trade["entry"] == 11
    assert trade["exit"] == 14
    gross = (14 - 11) * trade["qty"]
    assert trade["pnl"] < gross


def test_changing_the_future_does_not_change_past_signals():
    n = 80
    price = 100 + np.arange(n) * 0.2 + np.sin(np.arange(n) / 5) * 3
    frame = _frame(price.tolist(), price.tolist())
    strategy = get_strategy("ma_cross")
    first = strategy.signal(frame, strategy.defaults)
    changed = frame.copy()
    changed.loc[changed.index[-1], "c"] = 1
    changed.loc[changed.index[-1], "o"] = 1
    second = strategy.signal(changed, strategy.defaults)
    assert first.iloc[:-1].tolist() == second.iloc[:-1].tolist()


def test_tuning_does_not_look_at_the_later_part():
    n = 200
    price = 100 + np.arange(n) * 0.1 + np.sin(np.arange(n) / 6) * 5
    frame = _frame(price.tolist(), price.tolist())
    wrecked = frame.copy()
    wrecked.loc[140:, ["o", "h", "l", "c"]] = wrecked.loc[140:, ["o", "h", "l", "c"]] * 0.4
    strategy = get_strategy("ma_cross")
    states = ["neutral"] * n
    original = evaluate(frame, strategy, "US.TEST", COSTS, states)
    other = evaluate(wrecked, strategy, "US.TEST", COSTS, states)
    assert original["params"] == other["params"]
    assert original["sample"] == "oos"
    assert original["rank"]["ALL"] == original["insample"]["stats"]["expectancy"]
    assert original["by_state"]["ALL"]["too_few"] is True or original["by_state"]["ALL"]["n"] >= 0


def test_hk_and_us_costs_differ():
    hk = trade_cost("HK.00700", 100, 100, "SELL", COSTS)
    us = trade_cost("US.AAPL", 100, 100, "SELL", COSTS)
    assert hk > us
    buy = trade_cost("HK.00700", 100, 100, "BUY", COSTS)
    assert buy == hk and buy >= 100 * 100 * COSTS["hk_stamp_rate"]


def test_short_gains_when_price_falls_and_pays_to_borrow():
    frame = _frame([10, 11, 12, 13, 9])
    signal = pd.Series([1, 0, 0, -1, 0])
    free = run_backtest(frame, signal, "US.TEST", {**COSTS, "short_borrow_rate": 0.0}, cash=10_000, short=True)
    paid = run_backtest(frame, signal, "US.TEST", {**COSTS, "short_borrow_rate": 0.5}, cash=10_000, short=True)
    trade = free["trades"][0]
    assert trade["entry"] == 11 and trade["exit"] == 9
    assert 0 < trade["pnl"] < (11 - 9) * trade["qty"]
    assert paid["trades"][0]["pnl"] < trade["pnl"]
    assert abs(free["stats"]["end_equity"] - (10_000 + trade["pnl"])) < 1e-6
    rising = run_backtest(_frame([10, 11, 12, 13, 14]), signal, "US.TEST", COSTS, cash=10_000, short=True)
    assert rising["trades"][0]["pnl"] < 0
    held = run_backtest(_frame([10, 11, 12, 13, 14]), pd.Series([1, 0, 0, 0, 0]), "US.TEST", COSTS, cash=10_000, short=True)
    assert held["open"]["pnl_pct"] < 0
    assert held["stats"]["end_equity"] < 10_000


def test_a_position_is_long_or_short_never_both():
    frame = _frame([10, 11, 12, 13, 12, 9, 9])
    signal = pd.Series([1, 0, 2, 0, -1, 0, 0])
    result = run_backtest(frame, signal, "US.TEST", COSTS, cash=10_000, full=True)
    first, second = result["trades"]
    assert (first["side"], first["entry"], first["exit"]) == ("long", 11, 13)
    assert (second["side"], second["entry"], second["exit"]) == ("short", 13, 9)
    assert first["exit_ts"] == second["entry_ts"]
    assert first["pnl"] > 0 and second["pnl"] > 0
    assert abs(result["stats"]["end_equity"] - (10_000 + first["pnl"] + second["pnl"])) < 1e-6
    assert result["open"] is None

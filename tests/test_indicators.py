import math

import numpy as np
import pandas as pd

from app.indicators import (
    boll, cci, cmf, compute, ema, kdj, macd, obv, psy, roc, rsi, sma, trix,
    volume_ratio, wilder, williams_r, wma, bias, atr, donchian, adx,
)


def _frame(closes, highs=None, lows=None, volumes=None):
    closes = list(closes)
    n = len(closes)
    return pd.DataFrame({
        "o": closes,
        "h": highs or closes,
        "l": lows or closes,
        "c": closes,
        "v": volumes or [100.0] * n,
        "turnover_rate": [1.0] * n,
    })


def test_sma_and_ema_and_wma():
    series = pd.Series([1.0, 2, 3, 4, 5])
    got = sma(series, 3).tolist()
    assert math.isnan(got[0]) and math.isnan(got[1])
    assert got[2:] == [2, 3, 4]
    ema_values = ema(pd.Series([1.0, 2, 3, 4]), 3).tolist()
    assert ema_values[0] == 1
    assert ema_values[1] == 1.5
    assert ema_values[2] == 2.25
    assert ema_values[3] == 3.125
    assert abs(wma(pd.Series([1.0, 2, 3]), 3).iloc[2] - 14 / 6) < 1e-9


def test_wilder_and_rsi_match_hand_calculation():
    smoothed = wilder(pd.Series([1.0, 2, 3, 4, 5, 6]), 3)
    assert smoothed.iloc[2] == 2
    assert smoothed.iloc[3] == 8 / 3
    assert abs(smoothed.iloc[4] - 31 / 9) < 1e-9
    assert abs(smoothed.iloc[5] - 116 / 27) < 1e-9
    line = rsi(pd.Series([10.0, 11, 12, 11, 10, 11]), 3)
    assert abs(line.iloc[3] - (100 - 100 / 3)) < 1e-9
    assert abs(line.iloc[4] - (100 - 100 / 1.8)) < 1e-6


def test_boll_uses_population_std_and_macd_bar_is_doubled():
    mid, up, low, _b, _w = boll(pd.Series([1.0, 2, 3]), 3, 2)
    std = math.sqrt(2 / 3)
    assert mid.iloc[2] == 2
    assert abs(up.iloc[2] - (2 + 2 * std)) < 1e-9
    assert abs(low.iloc[2] - (2 - 2 * std)) < 1e-9
    close = pd.Series([float(v) for v in range(1, 40)])
    dif, dea, hist = macd(close)
    assert np.allclose(hist.to_numpy(), (2 * (dif - dea)).to_numpy())


def test_kdj_starts_at_50_and_cmf_zero_bar_and_volume_ratio():
    k, d, j = kdj(pd.Series([10.0, 11, 12]), pd.Series([8.0, 9, 10]), pd.Series([9.0, 10, 11]), 3)
    assert abs(k.iloc[2] - 175 / 3) < 1e-9
    assert abs(d.iloc[2] - 475 / 9) < 1e-9
    assert abs(j.iloc[2] - 625 / 9) < 1e-9
    flow = cmf(
        pd.Series([10.0, 12]),
        pd.Series([10.0, 8]),
        pd.Series([10.0, 11]),
        pd.Series([100.0, 50]),
        2,
    )
    # First bar has high == low, so its money-flow value is 0.
    # Second bar: ((11-8)-(12-11))/(12-8) = (3-1)/4 = 0.5; mfv = 25; sum mfv = 25; sum v = 150.
    assert abs(flow.iloc[1] - 25 / 150) < 1e-9
    ratio = volume_ratio(pd.Series([10, 10, 10, 10, 10, 50], dtype=float), 5)
    assert ratio.iloc[5] == 5


def test_remaining_indicators_against_hand_values():
    frame = _frame([1, 2, 2, 1], volumes=[10, 10, 10, 10])
    assert obv(frame["c"], frame["v"]).tolist() == [0, 10, 10, 0]
    closes = pd.Series([1.0, 2, 3, 2, 3])
    assert psy(closes, 4).iloc[4] == 75
    assert bias(pd.Series([1.0, 2, 3]), 3).iloc[2] == 50
    wr = williams_r(pd.Series([5.0, 6, 7]), pd.Series([1.0, 2, 3]), pd.Series([4.0, 5, 6]), 3)
    assert abs(wr.iloc[2] - 100 / 6) < 1e-9
    assert roc(pd.Series([10.0, 11, 12, 13]), 2).iloc[2] == 120
    high = pd.Series([10.0, 12, 11])
    low = pd.Series([8.0, 9, 9])
    close = pd.Series([9.0, 11, 10])
    assert abs(atr(high, low, close, 2).iloc[2] - 2.25) < 1e-9
    upper, _lower = donchian(pd.Series([1.0, 2, 3, 4]), pd.Series([1, 1, 1, 1]), 3, 2)
    assert upper.iloc[3] == 3
    plus, minus, _adx = adx(
        pd.Series([10.0, 12, 14, 16, 18, 20]),
        pd.Series([8.0, 10, 12, 14, 16, 18]),
        pd.Series([9.0, 11, 13, 15, 17, 19]),
        3,
    )
    assert plus.iloc[-1] > minus.iloc[-1]
    flat = pd.Series([5.0, 5, 5, 5])
    assert cci(flat, flat, flat, 3).iloc[3] == 0
    packed = compute(_frame([float(v) for v in range(1, 30)]))
    assert "turnover" in packed and "trix" in packed and "mfi" in packed
    assert trix(pd.Series([float(v) for v in range(1, 20)]), 3).notna().any()

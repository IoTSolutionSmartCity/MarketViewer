from datetime import datetime, timezone

from app.service import normalize_watchlist
from app.store import Store, resample
from app.updater import closes_changed, pick_backfill, pick_due
from app.util import week_start


def _ts(year, month, day):
    return int(datetime(year, month, day, tzinfo=timezone.utc).timestamp())


def test_resample_minute_buckets_and_weeks():
    base = 1_700_000_000
    base = base - (base % 300)
    rows = [
        {"ts": base, "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 10, "turnover_rate": 1},
        {"ts": base + 60, "o": 1.5, "h": 3, "l": 1, "c": 2, "v": 20, "turnover_rate": 2},
        {"ts": base + 300, "o": 2, "h": 2.5, "l": 1.5, "c": 2.2, "v": 5, "turnover_rate": 3},
    ]
    merged = resample(rows, 5)
    assert [row["ts"] for row in merged] == [base, base + 300]
    assert merged[0]["o"] == 1
    assert merged[0]["h"] == 3
    assert merged[0]["l"] == 0.5
    assert merged[0]["c"] == 2
    assert merged[0]["v"] == 30
    monday = _ts(2024, 1, 1)
    tuesday = _ts(2024, 1, 2)
    next_week = _ts(2024, 1, 8)
    weekly = resample([
        {"ts": monday, "o": 1, "h": 2, "l": 1, "c": 1.5, "v": 1, "turnover_rate": 0},
        {"ts": tuesday, "o": 1.5, "h": 4, "l": 1.2, "c": 3, "v": 2, "turnover_rate": 0},
        {"ts": next_week, "o": 3, "h": 3, "l": 3, "c": 3, "v": 1, "turnover_rate": 0},
    ], "week")
    assert weekly[0]["ts"] == week_start(monday)
    assert weekly[0]["c"] == 3
    assert weekly[0]["h"] == 4
    assert len(weekly) == 2


def test_store_round_trip_and_derived(tmp_path):
    store = Store(tmp_path / "m.db")
    store.upsert_stock("HK.00700", "腾讯", 100, 1)
    day = _ts(2024, 1, 2)
    store.upsert_candles("HK.00700", "1d", [
        {"ts": day, "o": 1, "h": 2, "l": 1, "c": 1.5, "v": 10, "turnover_rate": 0.2},
        {"ts": day + 86400, "o": 1.5, "h": 2, "l": 1.4, "c": 1.8, "v": 12, "turnover_rate": 0.3},
    ])
    again = store.candles("HK.00700", "1d")
    assert len(again) == 2
    assert again[1]["c"] == 1.8
    assert store.candles("HK.00700", "1w")[0]["v"] == 22
    store.upsert_candles("HK.00700", "1d", [
        {"ts": day + 86400, "o": 1.5, "h": 2, "l": 1.4, "c": 9, "v": 12, "turnover_rate": 0.3},
    ])
    assert store.candles("HK.00700", "1d")[-1]["c"] == 9
    assert store.stocks(monitored_only=True)[0]["name"] == "腾讯"


def test_raw_prices_adjusted_by_ratio(tmp_path):
    store = Store(tmp_path / "m.db")
    store.upsert_stock("HK.00700", "腾讯", 100, 1)
    days = [_ts(2024, 1, d) for d in (2, 3, 4, 5)]
    store.upsert_candles("HK.00700", "1d", [
        {"ts": days[0], "o": 10, "h": 10, "l": 10, "c": 10, "v": 100, "turnover_rate": 0},
        {"ts": days[1], "o": 10, "h": 10, "l": 10, "c": 10, "v": 100, "turnover_rate": 0},
        {"ts": days[2], "o": 2, "h": 2, "l": 2, "c": 1.8, "v": 500, "turnover_rate": 0},
        {"ts": days[3], "o": 1.8, "h": 1.8, "l": 1.8, "c": 1.8, "v": 500, "turnover_rate": 0},
    ])
    # Futu-style factors: a 5:1 split on day 3 and a 0.2 dividend on day 4.
    store.set_rehab("HK.00700", [(days[2], 0.2, 0.0), (days[3], 1.0, -0.2)])
    assert store.candles("HK.00700", "1d")[0]["c"] == 10
    store.set_price_mode("HK.00700", "raw")
    rows = store.candles("HK.00700", "1d")
    closes = [round(row["c"], 6) for row in rows]
    assert closes == [round(10 * 0.2 * 1.6 / 1.8, 6)] * 2 + [1.6, 1.8]
    assert rows[0]["v"] == 500
    assert all(row["l"] > 0 for row in rows)
    assert store.raw_candles("HK.00700", "1d")[0]["c"] == 10


def test_drop_history_removes_bars(tmp_path):
    store = Store(tmp_path / "m.db")
    store.upsert_stock("US.AMD", "AMD", 1, 1)
    store.upsert_candles("US.AMD", "1d", [
        {"ts": 1, "o": 1, "h": 1, "l": 1, "c": 1, "v": 1, "turnover_rate": 0},
    ])
    store.mark_updated("US.AMD")
    store.drop_history("US.AMD")
    assert store.candles("US.AMD", "1d") == []
    assert store.stock("US.AMD")["last_update"] is None


def test_watchlist_keeps_local_holdings(tmp_path):
    store = Store(tmp_path / "m.db")
    store.upsert_stock("HK.00700", "腾讯", 100, 0)
    store.upsert_stock("US.MSFT", "微软", 1, 0)
    store.set_holdings({"US.MSFT"})
    groups = normalize_watchlist([
        {"group_name": "全部", "group_type": "SYSTEM", "stocks": [
            {"code": "HK.00700", "name": "腾讯", "stock_type": "STOCK"},
        ]},
        {"group_name": "定投", "group_type": "CUSTOM", "stocks": [
            {"code": "HK.00700", "name": "腾讯", "stock_type": "STOCK"},
        ]},
    ], store)
    names = [group["group_name"] for group in groups]
    assert names == ["全部", "持仓", "定投"]
    assert {row["code"] for row in groups[0]["stocks"]} == {"HK.00700", "US.MSFT"}
    assert groups[1]["stocks"][0]["code"] == "US.MSFT"
    assert groups[1]["stocks"][0]["holding"] is True


def test_queue_priority_and_adjustment():
    now = 1_000_000
    stocks = [
        {"code": "A", "monitored": 1, "holding": 0, "last_update": now - 1000, "backfilled_1m": 0},
        {"code": "B", "monitored": 1, "holding": 1, "last_update": now - 900, "backfilled_1m": 1},
        {"code": "C", "monitored": 0, "holding": 1, "last_update": 0, "backfilled_1m": 0},
    ]
    assert pick_due(stocks, now, 800, {})["code"] == "B"
    assert pick_backfill(stocks, now, {})["code"] == "A"
    old = [{"ts": 1, "c": 10}, {"ts": 2, "c": 11}, {"ts": 3, "c": 12}]
    assert closes_changed(old, [{"ts": 1, "c": 10}, {"ts": 2, "c": 14}])
    assert not closes_changed(old, [{"ts": 1, "c": 10}, {"ts": 3, "c": 99}])
    assert not closes_changed(old, [{"ts": 2, "c": 11.00001}])

import pytest

import numpy as np

import app.trader as trader_module
from app.config import Config
from app.futu_client import FutuError
from app.store import Store
from app.trader import Trader, account_cash, exchange_now, is_option, pick_account

ACCOUNTS = [
    {"acc_id": 1, "trd_env": "REAL", "trdmarket_auth": ["HK", "US"], "acc_status": "ACTIVE"},
    {"acc_id": 2, "trd_env": "SIMULATE", "trdmarket_auth": ["HK"], "sim_acc_type": "STOCK"},
    {"acc_id": 3, "trd_env": "SIMULATE", "trdmarket_auth": ["US"], "sim_acc_type": "STOCK"},
    {"acc_id": 4, "trd_env": "SIMULATE", "trdmarket_auth": ["US"], "sim_acc_type": "OPTION"},
]


class FakeClient:
    def __init__(self):
        self.placed = []
        self.open_orders = []
        self.session = "AFTERNOON"
        self.assets = 100000
        self.fail_positions = False
        self.currencies = []
        self.cancelled = []
        self.connected = True

    def accounts(self):
        return ACCOUNTS

    def unlock(self, password):
        return None

    def place_order(self, **kwargs):
        self.placed.append(kwargs)
        return {"order_id": "OID-1", "order_status": "SUBMITTED"}

    def cancel_order(self, **kwargs):
        self.cancelled.append(kwargs)

    def positions(self, trd_env, acc_id):
        if self.fail_positions:
            raise FutuError("offline")
        return []

    def funds(self, trd_env, acc_id, currency="HKD"):
        self.currencies.append(currency)
        return {"available_funds": 100000, "cash": 100000, "total_assets": self.assets}

    def orders(self, trd_env, acc_id):
        return self.open_orders

    def market_states(self, codes):
        return [{"code": code, "market_state": self.session} for code in codes]


def _trader(tmp_path):
    config = Config(tmp_path / "config.json")
    store = Store(tmp_path / "m.db")
    fake = FakeClient()
    return Trader(fake, store, config), fake, store, config


def _order(env, code="US.AAPL"):
    return dict(
        code=code, side="BUY", qty=1, price=10, order_type="NORMAL",
        trd_env=env, reason="test", confirmed=True,
    )


def test_simulated_cash_ignores_na_buying_power():
    assert account_cash({"available_funds": "N/A", "power": 0, "cash": 230992.1}) == 230992.1
    assert account_cash({"available_funds": "N/A", "power": 0, "cash": -240978.4}) == -240978.4
    assert account_cash({"available_funds": 5000, "cash": 9000}) == 5000


def test_account_is_picked_from_mode_market_and_asset():
    assert pick_account(ACCOUNTS, "SIMULATE", "STOCK", "HK")["acc_id"] == 2
    assert pick_account(ACCOUNTS, "SIMULATE", "STOCK", "US")["acc_id"] == 3
    assert pick_account(ACCOUNTS, "SIMULATE", "OPTION", "US")["acc_id"] == 4
    assert pick_account(ACCOUNTS, "REAL", "STOCK", "US")["acc_id"] == 1
    mainland = {"acc_id": 9, "trd_env": "SIMULATE", "trdmarket_auth": ["CN"], "sim_acc_type": "STOCK"}
    assert pick_account(ACCOUNTS + [mainland], "SIMULATE", "STOCK", "HK")["acc_id"] == 2
    assert pick_account([mainland], "SIMULATE", "STOCK", "") is None
    assert is_option("US.AAPL260116C200000")
    assert not is_option("US.AAPL")


def test_real_orders_stay_locked_and_password_is_not_saved(tmp_path):
    trader, fake, _store, config = _trader(tmp_path)
    with pytest.raises(PermissionError):
        trader.place(**_order("REAL"))
    with pytest.raises(PermissionError):
        trader.set_mode("REAL")
    assert fake.placed == []
    trader.unlock("secret-pass")
    assert trader.unlocked is True
    assert "secret-pass" not in config.path.read_text()
    assert all("secret-pass" not in str(value) for value in trader.__dict__.values() if not hasattr(value, "orders"))
    with pytest.raises(PermissionError):
        trader.place(**_order("REAL"))
    trader.set_mode("REAL")
    trader.place(**_order("REAL"))
    trader.place(**_order("SIMULATE", "HK.00700"))
    assert [(item["trd_env"], item["acc_id"]) for item in fake.placed] == [("REAL", "1"), ("SIMULATE", "2")]
    with pytest.raises(PermissionError):
        trader.place(**{**_order("SIMULATE"), "confirmed": False})
    trader.set_mode("SIMULATE")
    with pytest.raises(PermissionError):
        trader.place(**_order("REAL"))


def test_real_auto_needs_its_own_switch_and_kill_cancels_app_orders(tmp_path):
    trader, fake, store, _config = _trader(tmp_path)
    trader.unlock("pw")
    with pytest.raises(PermissionError):
        trader.set_real_auto(True)
    trader.set_mode("REAL")
    with pytest.raises(PermissionError):
        trader.place(**{**_order("REAL"), "source": "auto"})
    trader.set_real_auto(True)
    trader.place(**{**_order("REAL"), "source": "auto"})
    store.save_rule("US.AAPL", "ma_cross", "1d", True, "SIMULATE", "")
    result = trader.kill()
    assert result["cancelled"] == 1
    assert fake.cancelled[0]["trd_env"] == "REAL"
    assert trader.killed is True
    assert trader.real_auto_enabled is False
    assert store.rules()[0]["enabled"] == 0
    with pytest.raises(PermissionError):
        trader.place(**{**_order("SIMULATE"), "source": "auto"})
    trader.set_mode("SIMULATE")
    assert trader.real_auto_enabled is False


def test_loss_limit_fails_closed_and_counts_each_account(tmp_path):
    trader, fake, store, config = _trader(tmp_path)
    config.data["daily_loss_limit"] = 500
    store.save_rule("US.AAPL", "ma_cross", "1d", True, "SIMULATE", "")
    assert trader._loss_hit() is False
    fake.fail_positions = True
    assert trader._loss_hit() is True
    assert trader.loss_stopped is False
    fake.fail_positions = False
    fake.assets = 99400
    assert trader._loss_hit() is True
    assert trader.loss_stopped is True
    assert store.rules()[0]["enabled"] == 0


def _auto_setup(tmp_path, monkeypatch, age_days=0):
    trader, fake, store, _config = _trader(tmp_path)
    code = "US.AAPL"
    today = exchange_now(code) // 86400 * 86400 - age_days * 86400
    rows = [
        {"ts": today - (69 - i) * 86400, "o": 10, "h": 11, "l": 9, "c": 10 + (i == 69), "v": 1000, "turnover_rate": 0}
        for i in range(70)
    ]
    store.upsert_stock(code, "Apple", 1, 1)
    store.set_price_mode(code, "raw")
    store.upsert_candles(code, "1d", rows)
    store.mark_updated(code)
    store.save_rule(code, "ma_cross", "1d", True, "SIMULATE", "")

    class Book:
        def __init__(self, frame, states):
            self.n = len(frame)

        def build(self, spec):
            signal = np.zeros(self.n)
            signal[-2] = 1
            return signal

    monkeypatch.setattr(trader_module, "SignalBook", Book)
    return trader, fake, store


def test_auto_order_uses_newest_price_and_stock_currency(tmp_path, monkeypatch):
    trader, fake, store = _auto_setup(tmp_path, monkeypatch)
    trader._auto_once()
    assert len(fake.placed) == 1
    assert fake.placed[0]["price"] == 11
    assert fake.currencies[-1] == "USD"
    trader._auto_once()
    assert len(fake.placed) == 1


def test_simulated_auto_orders_even_when_closed_or_stale(tmp_path, monkeypatch):
    trader, fake, store = _auto_setup(tmp_path, monkeypatch)
    fake.session = "CLOSED"
    trader._auto_once()
    assert len(fake.placed) == 1
    assert fake.placed[0]["trd_env"] == "SIMULATE"
    assert store.rules()[0]["last_signal_ts"] is not None

    pending, pending_fake, _ = _auto_setup(tmp_path / "pend", monkeypatch)
    pending_fake.open_orders = [{"code": "US.AAPL", "order_status": "SUBMITTED"}]
    pending._auto_once()
    assert pending_fake.placed == []

    stale, stale_fake, _ = _auto_setup(tmp_path / "old", monkeypatch, age_days=5)
    stale._auto_once()
    assert len(stale_fake.placed) == 1
    assert "模拟账户" in stale.status["auto_note"]


def test_a_short_step_only_sells_what_is_held(tmp_path, monkeypatch):
    class ShortStep:
        def __init__(self, frame, states):
            self.n = len(frame)

        def build(self, spec):
            signal = np.zeros(self.n)
            signal[-2] = 2
            return signal

    flat, flat_fake, _ = _auto_setup(tmp_path / "flat", monkeypatch)
    monkeypatch.setattr(trader_module, "SignalBook", ShortStep)
    flat._auto_once()
    assert flat_fake.placed == []

    held, held_fake, _ = _auto_setup(tmp_path / "held", monkeypatch)
    monkeypatch.setattr(trader_module, "SignalBook", ShortStep)
    held_fake.positions = lambda trd_env, acc_id: [{"code": "US.AAPL", "qty": 30, "can_sell_qty": 30}]
    held._auto_once()
    assert len(held_fake.placed) == 1
    assert held_fake.placed[0]["qty"] == 30
    assert "SELL" in str(held_fake.placed[0]["side"]).upper()

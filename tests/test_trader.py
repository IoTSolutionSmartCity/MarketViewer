import pytest

from app.config import Config
from app.store import Store
from app.trader import Trader, is_option, pick_account

ACCOUNTS = [
    {"acc_id": 1, "trd_env": "REAL", "trdmarket_auth": ["HK", "US"], "acc_status": "ACTIVE"},
    {"acc_id": 2, "trd_env": "SIMULATE", "trdmarket_auth": ["HK"], "sim_acc_type": "STOCK"},
    {"acc_id": 3, "trd_env": "SIMULATE", "trdmarket_auth": ["US"], "sim_acc_type": "STOCK"},
    {"acc_id": 4, "trd_env": "SIMULATE", "trdmarket_auth": ["US"], "sim_acc_type": "OPTION"},
]


class FakeClient:
    def __init__(self):
        self.orders = []
        self.cancelled = []
        self.connected = True

    def accounts(self):
        return ACCOUNTS

    def unlock(self, password):
        return None

    def place_order(self, **kwargs):
        self.orders.append(kwargs)
        return {"order_id": "OID-1", "order_status": "SUBMITTED"}

    def cancel_order(self, **kwargs):
        self.cancelled.append(kwargs)

    def positions(self, trd_env, acc_id):
        return []

    def funds(self, trd_env, acc_id):
        return {"available_funds": 100000, "cash": 100000}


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


def test_account_is_picked_from_mode_market_and_asset():
    assert pick_account(ACCOUNTS, "SIMULATE", "STOCK", "HK")["acc_id"] == 2
    assert pick_account(ACCOUNTS, "SIMULATE", "STOCK", "US")["acc_id"] == 3
    assert pick_account(ACCOUNTS, "SIMULATE", "OPTION", "US")["acc_id"] == 4
    assert pick_account(ACCOUNTS, "REAL", "STOCK", "US")["acc_id"] == 1
    assert is_option("US.AAPL260116C200000")
    assert not is_option("US.AAPL")


def test_real_orders_stay_locked_and_password_is_not_saved(tmp_path):
    trader, fake, _store, config = _trader(tmp_path)
    with pytest.raises(PermissionError):
        trader.place(**_order("REAL"))
    with pytest.raises(PermissionError):
        trader.set_mode("REAL")
    assert fake.orders == []
    trader.unlock("secret-pass")
    assert trader.unlocked is True
    assert "secret-pass" not in config.path.read_text()
    assert all("secret-pass" not in str(value) for value in trader.__dict__.values() if not hasattr(value, "orders"))
    with pytest.raises(PermissionError):
        trader.place(**_order("REAL"))
    trader.set_mode("REAL")
    trader.place(**_order("REAL"))
    trader.place(**_order("SIMULATE", "HK.00700"))
    assert [(item["trd_env"], item["acc_id"]) for item in fake.orders] == [("REAL", "1"), ("SIMULATE", "2")]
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

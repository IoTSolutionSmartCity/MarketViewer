import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.plans import all_specs
from app.strategies import BY_ID


def _client(tmp_path):
    app = create_app(tmp_path / "config.json", tmp_path / "market.db", auto_connect=False)
    return TestClient(app, base_url="http://127.0.0.1"), tmp_path / "config.json"


def test_host_origin_and_secret_handling(tmp_path):
    client, config_path = _client(tmp_path)
    with client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/").status_code == 200
        assert "MarketViewer" in client.get("/").text
        foreign = client.post(
            "/api/config",
            json={"ai_model": "x"},
            headers={"origin": "http://evil.example"},
        )
        assert foreign.status_code == 403
        wrong_host = client.get("/api/health", headers={"host": "evil.example"})
        assert wrong_host.status_code == 403
        saved = client.post("/api/config", json={"ai_key": "sk-secret-1234", "trade_password": "nope"})
        assert saved.status_code == 200
        body = saved.json()
        assert "sk-secret-1234" not in json.dumps(body)
        assert body["ai_key_set"] is True
        assert body["ai_key_masked"].endswith("1234")
        text = Path(config_path).read_text()
        assert "nope" not in text
        assert "trade_password" not in text
        kept = client.post("/api/config", json={"ai_key": ""})
        assert kept.json()["ai_key_set"] is True
        blocked = client.post("/api/orders", json={
            "code": "US.AAPL", "side": "BUY", "qty": 1, "price": 10,
            "order_type": "NORMAL", "trd_env": "REAL", "acc_id": "1", "confirmed": True,
        })
        assert blocked.status_code == 403
        assert client.post("/api/mode", json={"env": "REAL"}).status_code == 403
        assert client.get("/api/status").json()["trading"]["env"] == "SIMULATE"
        library = client.get("/api/library")
        assert library.status_code == 200
        assert len(library.json()["indicators"]) == 21
        assert len(library.json()["strategies"]) == len(BY_ID)
        assert library.json()["plan_count"] == len(all_specs())
        assert client.post("/api/monitor", json={"items": [{"code": "腾讯"}]}).status_code == 400
        assert client.post("/api/monitor", json={"items": [{"code": "HK.00700"}]}).status_code == 200
        assert client.get("/api/overview").json()["fit_pending"] == 0


def test_only_the_futu_module_imports_futu():
    root = Path(__file__).resolve().parents[1] / "app"
    for path in root.glob("*.py"):
        if path.name == "futu_client.py":
            continue
        text = path.read_text(encoding="utf-8")
        assert "import futu" not in text
        assert "from futu" not in text

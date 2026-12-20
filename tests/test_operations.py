from datetime import datetime, timezone
from fastapi.testclient import TestClient
from app.main import app
from app import store


def test_operational_endpoints_and_audit(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "ops.db"))
    store.clear_signals()
    with TestClient(app) as client:
        assert client.get("/health/ready").status_code == 200
        payload = {"entity": "Ops corridor", "topic": "transport", "value": "open",
                   "source_name": "Control room", "source_type": "official",
                   "observed_at": datetime.now(timezone.utc).isoformat()}
        created = client.post("/signals", json=payload)
        assert created.status_code == 201
        assert client.get("/metrics").json()["signal_count"] == 1
        export = client.get("/export/signals.csv")
        assert export.status_code == 200
        assert "Ops corridor" in export.text
        audit = client.get("/audit").json()
        assert any(item["action"] == "signal.created" for item in audit)
        assert any(item["action"] == "signals.exported" for item in audit)


def test_audit_limit_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "audit.db"))
    with TestClient(app) as client:
        assert client.get("/audit?limit=0").status_code == 400

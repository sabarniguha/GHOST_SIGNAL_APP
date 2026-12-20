from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from app.main import app
from app import store
from app.models import Signal, SourceType
from app.assurance import build_decision_brief


def _signal(value, source, dependency=None, minutes=2):
    return Signal(entity="Bridge A", topic="transport", value=value, source_name=source,
                  source_type=SourceType.official if source.startswith("Agency") else SourceType.community,
                  observed_at=datetime.now(timezone.utc)-timedelta(minutes=minutes),
                  dependency_group=dependency)


def test_decision_brief_exposes_cluster_sensitivity():
    records = [_signal("open", "Agency One", "agency-feed"),
               _signal("open", "Copied Blog", "agency-feed"),
               _signal("closed", "Local Witness", "independent-witness")]
    brief = build_decision_brief(records)
    assert brief["source_concentration"]["clusters"] == 2
    assert brief["robustness"]["tests"]
    assert brief["freshness_forecast"][0]["hours_from_now"] == 1
    assert "limitations" in brief


def test_audit_hash_chain_and_alert_ack(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "assurance.db"))
    store.initialize()
    store.add_audit_event("test.event", actor="tester", details={"ok": True})
    assert store.verify_audit_chain()["valid"] is True
    with TestClient(app) as client:
        payload = {"entity": "Bridge A", "topic": "transport", "value": "open",
                   "source_name": "Agency A", "source_type": "official",
                   "observed_at": datetime.now(timezone.utc).isoformat()}
        assert client.post("/signals", json=payload).status_code == 201
        integrity = client.get("/audit/integrity").json()
        assert integrity["valid"] is True


def test_audit_chain_detects_tampering(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "tamper.db"))
    store.initialize()
    store.add_audit_event("original", details={"value": 1})
    import sqlite3
    with sqlite3.connect(store.DB_PATH) as conn:
        conn.execute("UPDATE audit_events SET action='altered' WHERE id=1")
    assert store.verify_audit_chain()["valid"] is False


def test_decision_brief_endpoint_and_alert_ack(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "routes.db"))
    store.clear_signals()
    with TestClient(app) as client:
        now = datetime.now(timezone.utc).isoformat()
        base = {"entity": "Signal Hill", "topic": "transport", "source_type": "official", "observed_at": now}
        first = {**base, "value": "open", "source_name": "Agency North", "dependency_group": "north-feed"}
        second = {**base, "value": "closed", "source_name": "Agency South", "dependency_group": "south-feed"}
        assert client.post("/signals", json=first).status_code == 201
        assert client.post("/signals", json=second).status_code == 201
        brief = client.get("/assurance/decision-brief?entity=Signal%20Hill&topic=transport")
        assert brief.status_code == 200
        assert "robustness" in brief.json()
        alerts = client.get("/alerts").json()["alerts"]
        assert alerts
        ack = client.post(f"/alerts/{alerts[0]['id']}/ack", json={"actor": "analyst", "note": "Investigating"})
        assert ack.status_code == 200
        assert client.get("/audit/acknowledgements").json()

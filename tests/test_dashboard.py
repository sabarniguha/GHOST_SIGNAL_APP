from datetime import datetime, timedelta, timezone
from app.models import Signal, SourceType
from app.store import clear_signals, add_signal
from app.dashboard import build_overview, graph_for


def make(value, source, minutes=1):
    return Signal(entity="Demo route", topic="train_status", value=value,
        source_name=source, source_type=SourceType.community,
        observed_at=datetime.now(timezone.utc)-timedelta(minutes=minutes),
        dependency_group=source)


def setup_function():
    clear_signals()


def test_overview_counts_and_conflict_alert():
    add_signal(make("delayed", "Station volunteer"))
    add_signal(make("running normally", "Commuter group"))
    data = build_overview()
    assert data["totals"]["reports"] == 2
    assert data["totals"]["contradictions"] == 1
    assert any(a["type"] == "contradiction" for a in data["alerts"])


def test_graph_returns_provenance_nodes_and_edges():
    add_signal(make("delayed", "Station volunteer"))
    graph = graph_for("Demo route", "train_status")
    assert {node["kind"] for node in graph["nodes"]} >= {"source", "signal", "claim"}
    assert graph["edges"]


def test_dashboard_routes_are_served():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        page = client.get("/dashboard")
        assert page.status_code == 200
        assert "GHOST SIGNAL" in page.text
        assert client.get("/static/dashboard.js").status_code == 200
        assert client.get("/dashboard/overview").status_code == 200
        assert client.get("/alerts").status_code == 200

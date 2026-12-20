from datetime import datetime,timezone
from fastapi.testclient import TestClient
from app.main import app
from app.store import clear_signals
def test_api_endpoints(tmp_path,monkeypatch):
    from app import store
    monkeypatch.setattr(store,"DB_PATH",str(tmp_path/"test.db"))
    clear_signals()
    with TestClient(app) as c:
        assert c.get("/").json()["version"]=="2.7.1"
        payload={"entity":"Demo route","topic":"train_status","value":"delayed","source_name":"Station","source_type":"community","observed_at":datetime.now(timezone.utc).isoformat()}
        assert c.post("/signals",json=payload).status_code==201
        assert len(c.get("/signals").json())==1
        assert c.post("/analyze",json={"entity":"Demo route","topic":"train_status"}).status_code==200
        fb={"source_name":"Station","source_type":"community","correct":True}
        assert c.post("/reliability/feedback",json=fb).status_code==201

def test_new_intelligence_endpoints(tmp_path, monkeypatch):
    from app import store
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "advanced.db"))
    store.clear_signals()
    with TestClient(app) as client:
        now = datetime.now(timezone.utc).isoformat()
        response = client.post("/signals", json={"entity":"Test corridor", "topic":"train_status", "value":"delayed", "source_name":"Ops desk", "source_type":"official", "observed_at":now})
        assert response.status_code == 201
        signal_id = response.json()["id"]
        assert client.get("/incidents").status_code == 200
        assert len(client.get("/timeline?limit=5").json()) >= 1
        review = client.post(f"/signals/{signal_id}/review", json={"reviewer":"Analyst", "verdict":"verified"})
        assert review.status_code == 201
        assert review.json()["reliability_updated"] is True
        assert len(client.get("/reviews").json()) >= 1
        assert client.post("/sources/verify", json={"url":"http://127.0.0.1/"}).status_code == 400

def test_investigate_fallback(tmp_path, monkeypatch):
    from app import store
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "investigate.db"))
    store.clear_signals()
    with TestClient(app) as client:
        payload={"entity":"Demo route", "topic":"train_status", "value":"normal", "source_name":"Dispatch", "source_type":"official", "observed_at":datetime.now(timezone.utc).isoformat()}
        client.post("/signals", json=payload)
        result=client.post("/investigate", json={"entity":"Demo route", "topic":"train_status", "question":"Is it running?"})
        assert result.status_code == 200
        assert result.json()["mode"] in {"deterministic_fallback", "strands"}

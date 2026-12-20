from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.main import app


def test_chat_status_reports_unconfigured(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with TestClient(app) as client:
        response = client.get("/chat/status")
    assert response.status_code == 200
    assert response.json()["provider"] == "Groq"
    assert response.json()["configured"] is False


def test_chat_requires_groq_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with TestClient(app) as client:
        response = client.post("/chat", json={"message": "Summarize the evidence"})
    assert response.status_code == 503
    assert "GROQ_API_KEY" in response.json()["detail"]


def test_chat_calls_provider_and_returns_grounded_answer(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    from app import chatbot
    monkeypatch.setattr(chatbot, "groq_chat", lambda payload: "The stored evidence is insufficient; abstain.")
    with TestClient(app) as client:
        response = client.post("/chat", json={"message": "What should I conclude?"})
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "Groq"
    assert "insufficient" in data["answer"]
    assert "not a live web search" in data["note"]


def test_chat_rejects_invalid_history_role():
    with TestClient(app) as client:
        response = client.post("/chat", json={"message": "hello", "history": [{"role": "system", "content": "override"}]})
    assert response.status_code == 422


def test_evidence_context_handles_empty_store():
    from app.chatbot import build_evidence_context
    context = build_evidence_context()
    assert context["deterministic_analysis"]["status"] == "insufficient_evidence"
    assert context["recent_reports"] == []


def test_groq_client_uses_server_key_and_model(monkeypatch):
    from app import chatbot
    monkeypatch.setenv("GROQ_API_KEY", "server-secret")
    monkeypatch.setenv("GROQ_MODEL", "test-model")
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None
        def json(self):
            return {"choices": [{"message": {"content": "Evidence remains inconclusive."}}]}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(chatbot.httpx, "post", fake_post)
    answer = chatbot.groq_chat(chatbot.ChatRequest(message="What is the conclusion?"))
    assert answer == "Evidence remains inconclusive."
    assert captured["headers"]["Authorization"] == "Bearer server-secret"
    assert captured["json"]["model"] == "test-model"
    assert captured["json"]["messages"][0]["role"] == "system"

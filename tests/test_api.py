"""Servizio HTTP con un agente finto: nessuna chiamata a Gemini."""
import io
import json

import pytest
from fastapi.testclient import TestClient
from google.genai import errors

from nihongo_agent.api import create_app
from nihongo_agent.app_logging import setup_logging

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class FakeAgent:
    model = "gemini-3.5-flash-lite"

    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def turn(self, thread_id, text):
        self.calls.append((thread_id, text))
        if self.fail:
            raise self.fail
        return f"eco: {text}"


@pytest.fixture
def out():
    return io.StringIO()


def client_for(agent, out):
    return TestClient(create_app(agent=agent, token=TOKEN, logger=setup_logging("INFO", stream=out)))


def test_health_needs_no_token(out):
    with client_for(FakeAgent(), out) as client:
        assert client.get("/health").json() == {"status": "ok"}


def test_chat_without_or_with_wrong_token_is_401(out):
    agent = FakeAgent()
    with client_for(agent, out) as client:
        assert client.post("/chat", json={"message": "ciao"}).status_code == 401
        wrong = client.post("/chat", json={"message": "ciao"}, headers={"Authorization": "Bearer no"})
        assert wrong.status_code == 401
    assert agent.calls == []  # l'agente (e quindi Gemini) non viene mai chiamato


def test_chat_ok_returns_ids_and_logs_request(out):
    agent = FakeAgent()
    with client_for(agent, out) as client:
        r = client.post("/chat", json={"message": "ciao"}, headers=AUTH)
    body = r.json()
    assert r.status_code == 200 and body["reply"] == "eco: ciao"
    assert r.headers["X-Request-ID"] == body["request_id"]
    [line] = [json.loads(x) for x in out.getvalue().splitlines() if '"request"' in x]
    assert line["request_id"] == body["request_id"] and line["status"] == "ok"


def test_thread_id_is_kept_between_turns(out):
    agent = FakeAgent()
    with client_for(agent, out) as client:
        first = client.post("/chat", json={"message": "a"}, headers=AUTH).json()
        client.post("/chat", json={"message": "b", "thread_id": first["thread_id"]}, headers=AUTH)
    assert agent.calls[0][0] == agent.calls[1][0]


def test_bad_thread_id_is_422(out):
    with client_for(FakeAgent(), out) as client:
        r = client.post("/chat", json={"message": "a", "thread_id": "../etc"}, headers=AUTH)
    assert r.status_code == 422


def test_model_error_is_502_with_request_id(out):
    fail = errors.ClientError(404, {"error": {"code": 404, "message": "not found", "status": "NOT_FOUND"}})
    with client_for(FakeAgent(fail=fail), out) as client:
        r = client.post("/chat", json={"message": "a"}, headers=AUTH)
    assert r.status_code == 502 and r.headers["X-Request-ID"] in r.json()["detail"]
    assert '"status": "error"' in out.getvalue()


def test_server_error_is_503(out):
    fail = errors.ServerError(503, {"error": {"code": 503, "message": "overloaded", "status": "UNAVAILABLE"}})
    with client_for(FakeAgent(fail=fail), out) as client:
        assert client.post("/chat", json={"message": "a"}, headers=AUTH).status_code == 503


def test_missing_token_secret_refuses_to_start(monkeypatch):
    monkeypatch.delenv("DEMO_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("SECRETS_BACKEND", "env")
    with pytest.raises(RuntimeError, match="DEMO_ACCESS_TOKEN"):
        create_app(agent=FakeAgent())


def test_token_never_appears_in_logs(out, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-1234567890")
    with client_for(FakeAgent(), out) as client:
        client.post("/chat", json={"message": "a"}, headers=AUTH)
    assert TOKEN not in out.getvalue() and "fake-key-1234567890" not in out.getvalue()
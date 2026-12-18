"""The API's safeguards, with a fake answer function. Uses no quota and no model."""

import pytest
from fastapi.testclient import TestClient

from lawsearch import answer, api, embed

TOKEN = "test-token-123"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(test_db, monkeypatch):
    calls = []

    def fake_answer(conn, question, purpose="ask"):
        calls.append(question)
        conn.execute(
            """INSERT INTO trace (purpose, question, status, method, embed_model, llm, prompt_version, cost_usd)
               VALUES (%s, %s, 'ok', 'vector', 'm', %s, 'p', 0.01)""",
            (purpose, question, answer.LLM),
        )
        return {"trace_id": 1, "answer": "Ja [1].", "sources": ["Testloven § 1"], "abstained": False}

    monkeypatch.setenv("API_TOKEN", TOKEN)
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini-key")
    monkeypatch.setenv("DAILY_BUDGET_USD", "1.00")
    monkeypatch.setenv("RATE_PER_MINUTE", "100")
    monkeypatch.setattr(answer, "LLM", "gemini-3.8-flash")
    monkeypatch.setattr(answer, "answer", fake_answer)
    monkeypatch.setattr(embed, "model", lambda: None)
    monkeypatch.setattr(api, "connect", lambda: _NoClose(test_db))
    monkeypatch.setattr(api, "limiter", api.Limiter())
    with TestClient(api.app) as c:
        c.calls = calls
        c.db = test_db
        yield c


class _NoClose:
    """The test database connection, used as `with connect() as conn` without closing it."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *exc):
        return False


def test_answers_with_sources(client):
    r = client.post("/ask", json={"question": "Må jeg?"}, headers=AUTH)
    assert r.status_code == 200
    assert r.json() == {"answer": "Ja [1].", "sources": [{"number": 1, "citation": "Testloven § 1"}],
                        "abstained": False, "trace_id": 1}  # fmt: skip


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}])
def test_token_is_required(client, headers):
    assert client.post("/ask", json={"question": "Må jeg?"}, headers=headers).status_code == 401
    assert client.calls == []


def test_long_question_is_refused_before_the_model(client):
    r = client.post("/ask", json={"question": "x" * (api.MAX_QUESTION_CHARS + 1)}, headers=AUTH)
    assert r.status_code == 422 and client.calls == []


def test_rate_limit_per_client(client, monkeypatch):
    monkeypatch.setenv("RATE_PER_MINUTE", "2")
    codes = [client.post("/ask", json={"question": "Må jeg?"}, headers=AUTH).status_code for _ in range(3)]
    assert codes == [200, 200, 429] and len(client.calls) == 2


def test_budget_stops_calls_before_the_model(client):
    # Spent so far today leaves less than one worst-case call.
    client.db.execute(
        """INSERT INTO trace (purpose, status, method, embed_model, llm, prompt_version, cost_usd)
           VALUES ('api', 'ok', 'vector', 'm', 'x', 'p', %s)""",
        (1.00 - api.worst_case_cost() / 2,),
    )
    r = client.post("/ask", json={"question": "Må jeg?"}, headers=AUTH)
    assert r.status_code == 503 and client.calls == []


def test_yesterdays_spending_does_not_count(client):
    client.db.execute(
        """INSERT INTO trace (at, purpose, status, method, embed_model, llm, prompt_version, cost_usd)
           VALUES (now() - interval '2 days', 'api', 'ok', 'vector', 'm', 'x', 'p', 50)"""
    )
    assert client.post("/ask", json={"question": "Må jeg?"}, headers=AUTH).status_code == 200


def test_error_shows_a_trace_id_not_details(client, monkeypatch):
    def failing(conn, question, purpose="ask"):
        e = RuntimeError("Gemini API 500: internal detail, key secret-gemini-key")
        e.trace_id = 42
        raise e

    monkeypatch.setattr(answer, "answer", failing)
    r = client.post("/ask", json={"question": "Må jeg?"}, headers=AUTH)
    assert r.status_code == 502
    assert "42" in r.text and "secret" not in r.text and "internal" not in r.text


def test_secrets_never_in_responses(client):
    for r in (client.post("/ask", json={"question": "Må jeg?"}, headers=AUTH), client.get("/health"),
              client.get("/openapi.json"), client.post("/ask", json={}, headers=AUTH)):  # fmt: skip
        assert "secret-gemini-key" not in r.text and TOKEN not in r.text


def test_refuses_to_start_without_token(monkeypatch):
    monkeypatch.delenv("API_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="API_TOKEN"), TestClient(api.app):
        pass


def test_refuses_to_start_with_unknown_price(monkeypatch):
    monkeypatch.setenv("API_TOKEN", TOKEN)
    monkeypatch.setattr(answer, "LLM", "some-new-model")
    with pytest.raises(RuntimeError, match="no price"), TestClient(api.app):
        pass

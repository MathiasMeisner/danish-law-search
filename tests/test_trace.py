"""Answering and tracing, with a fake search and a fake Gemini API. Uses no quota and no model."""

import io
import json
import urllib.error
from datetime import date

import pytest

from lawsearch import answer, embed, trace

SOURCES = [("Testloven § 1", "Regel et", 0.9), ("Testloven § 2", "Regel to", 0.7)]


def reply(text="Ja [1].", finish="STOP"):
    return {
        "candidates": [{"finishReason": finish, "content": {"parts": [{"text": text}]}}],
        "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 100, "thoughtsTokenCount": 300},
    }


def http_error(code, body="busy"):
    return urllib.error.HTTPError("https://example.test", code, "x", {}, io.BytesIO(body.encode()))


@pytest.fixture
def api(monkeypatch):
    """The list of what the API does on each call: an exception to raise or a reply to give."""
    script = []

    def urlopen(req, timeout):
        step = script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return io.BytesIO(json.dumps(step).encode())

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("TRACE_CONTENT", raising=False)
    monkeypatch.setattr(answer, "LLM", "gemini-3.8-flash")
    monkeypatch.setattr(answer.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(answer.time, "sleep", lambda s: None)
    monkeypatch.setattr(answer, "retrieve", lambda conn, q: SOURCES)
    monkeypatch.setattr(embed, "model", lambda: None)
    return script


def traces(conn):
    cur = conn.execute("SELECT * FROM trace ORDER BY id")
    return [dict(zip((c.name for c in cur.description), row)) for row in cur]


def test_successful_call_is_traced(test_db, api):
    api.append(reply("Ja [1]. Og [7]."))
    r = answer.answer(test_db, "Må jeg?")
    assert r["tokens"] == {"input": 1000, "output": 400}
    (t,) = traces(test_db)
    assert (t["status"], t["question"], t["answer"]) == ("ok", "Må jeg?", "Ja [1]. Og [7].")
    assert t["sources"] == [{"citation": "Testloven § 1", "score": 0.9}, {"citation": "Testloven § 2", "score": 0.7}]
    assert (t["cited"], t["invented"], t["abstained"]) == (["Testloven § 1"], [7], False)
    assert (t["input_tokens"], t["output_tokens"], t["thinking_tokens"]) == (1000, 100, 300)
    assert t["cost_usd"] is not None and t["retries"] == []


def test_retries_are_recorded(test_db, api):
    api.extend([http_error(503), TimeoutError("slow"), reply()])
    answer.answer(test_db, "Må jeg?")
    (t,) = traces(test_db)
    assert (t["status"], t["retries"]) == ("ok", ["503", "timeout"])


def test_failed_call_is_traced_and_still_raises(test_db, api):
    api.append(http_error(429, "Generate content requests per day limit exceeded"))
    with pytest.raises(RuntimeError, match="429"):
        answer.answer(test_db, "Må jeg?")
    (t,) = traces(test_db)
    assert t["status"] == "failed" and "per day" in t["error"]
    assert t["answer"] is None and len(t["sources"]) == 2  # what was found before it failed


def test_cut_off_answer_fails_but_its_tokens_are_counted(test_db, api):
    api.append(reply(finish="MAX_TOKENS"))
    with pytest.raises(RuntimeError, match="MAX_TOKENS"):
        answer.answer(test_db, "Må jeg?")
    (t,) = traces(test_db)
    assert t["status"] == "failed" and t["thinking_tokens"] == 300 and t["cost_usd"] > 0


def test_content_can_be_left_out(test_db, api, monkeypatch):
    monkeypatch.setenv("TRACE_CONTENT", "0")
    api.append(reply())
    assert answer.answer(test_db, "Noget privat")["answer"] == "Ja [1]."
    (t,) = traces(test_db)
    assert t["question"] is None and t["answer"] is None and t["input_tokens"] == 1000


def test_a_tracing_problem_does_not_cost_the_answer(test_db, api, capsys):
    test_db.execute("DROP TABLE trace")
    api.append(reply())
    assert answer.answer(test_db, "Må jeg?")["answer"] == "Ja [1]."
    assert "trace not saved" in capsys.readouterr().err


def test_cost_follows_the_price_on_the_date():
    # 1M in + 1M out
    assert trace.cost_usd("gemini-3.8-flash", 10**6, 10**6, date(2026, 12, 31)) == pytest.approx(4.50)
    assert trace.cost_usd("gemini-3.8-flash", 10**6, 10**6, date(2027, 1, 1)) == pytest.approx(9.00)
    assert trace.cost_usd("unknown-model", 10**6, 10**6) is None

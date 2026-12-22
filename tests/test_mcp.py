"""The MCP server's tools and safeguards. The embedding model is faked, so this runs without PyTorch."""

import asyncio

import psycopg
import pytest
from mcp import Client
from starlette.testclient import TestClient

from lawsearch import embed, mcp_server
from tests.conftest import TEST_URL

AUTH = {"Authorization": "Bearer test-token"}
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}  # fmt: skip


@pytest.fixture
def laws(test_db, monkeypatch):
    # (law, §, text, vector). The query vector is [1, 0], so the order is given by the first number.
    rows = [
        ("Testloven", "1", "Aktindsigt.", [0.9, 0.1]),
        ("Testloven", "9", "Ni.", [0.5, 0.5]),
        ("Testloven", "9a", "x" * (mcp_server.MAX_HIT_CHARS + 1), [0.7, 0.3]),
        ("Andenloven", "1", "Noget andet.", [1.0, 0.0]),
        ("Gammelloven", "1", "Gælder ikke.", [1.0, 0.0]),
    ]
    for law, pid, text, vector in rows:
        law_id = test_db.execute(
            """INSERT INTO law (accession, eli, name, title, status) VALUES (%(n)s, '/eli/' || %(n)s, %(n)s, %(n)s, %(s)s)
               ON CONFLICT (name) DO UPDATE SET name = excluded.name RETURNING id""",
            {"n": law, "s": "Historic" if law == "Gammelloven" else "Valid"},
        ).fetchone()[0]
        chunk_id = test_db.execute(
            "INSERT INTO chunk (law_id, paragraph, citation, text) VALUES (%s, %s, %s, %s) RETURNING id",
            (law_id, pid, f"{law} § {pid}", text),
        ).fetchone()[0]
        test_db.execute("INSERT INTO chunk_embedding VALUES (%s, %s, %s::vector)", (chunk_id, embed.MODEL, str(vector)))
    monkeypatch.setattr(embed, "embed_query", lambda q: "[1, 0]")
    monkeypatch.setattr(mcp_server, "connect", lambda: psycopg.connect(TEST_URL))
    return test_db


def call(name, **args):
    async def run():
        async with Client(mcp_server.server) as c:
            return await c.call_tool(name, args)

    r = asyncio.run(run())
    return r.is_error, r.structured_content if not r.is_error else r.content[0].text


def cites(**args):
    error, content = call("search_law", **args)
    assert not error, content
    return [h["citation"] for h in content["result"]]


def test_offers_exactly_two_tools():
    async def run():
        async with Client(mcp_server.server) as c:
            return [t.name for t in (await c.list_tools()).tools]

    assert sorted(asyncio.run(run())) == ["get_paragraph", "search_law"]


def test_search_is_best_first_and_skips_laws_not_in_force(laws):
    assert cites(query="aktindsigt") == ["Andenloven § 1", "Testloven § 1", "Testloven § 9a", "Testloven § 9"]


def test_search_in_one_law_still_fills_the_limit(laws):
    assert cites(query="aktindsigt", law="testloven", limit=2) == ["Testloven § 1", "Testloven § 9a"]


def test_long_text_is_cut_in_search_but_not_in_get_paragraph(laws):
    hits = {h["paragraph"]: h for h in call("search_law", query="aktindsigt")[1]["result"]}
    assert hits["9a"]["truncated"] and len(hits["9a"]["text"]) == mcp_server.MAX_HIT_CHARS
    assert not hits["1"]["truncated"]
    assert len(call("get_paragraph", law="Testloven", paragraph="9a")[1]["text"]) == mcp_server.MAX_HIT_CHARS + 1


@pytest.mark.parametrize("args", [{"query": "x" * 501}, {"query": "aktindsigt", "limit": 11}, {"query": "aktindsigt", "limit": 0}])
def test_search_limits(laws, args):
    assert call("search_law", **args)[0]


@pytest.mark.parametrize(("written", "pid"), [
    ("30", "30"), ("§ 30", "30"), ("§15b", "15b"), ("§ 15 B", "15b"), ("§ 30, stk. 1, nr. 1", "30"),
    ("§ 15 b, nr. 5", "15b"), ("9 stk. 2", "9"), ("§ 9 nr. 2", "9"), ("§ 21, 2. pkt.", "21"),
])  # fmt: skip
def test_reads_the_ways_a_paragraph_is_written(written, pid):
    assert mcp_server.paragraph_id(written) == pid


@pytest.mark.parametrize("written", ["§§ 28 og 29", "30-33", "30, 31", "stk. 2", "", "§ 9 ab"])
def test_refuses_instead_of_guessing_a_paragraph(written):
    with pytest.raises(mcp_server.ToolError):
        mcp_server.paragraph_id(written)


def test_get_paragraph_gives_version_and_source(laws):
    error, p = call("get_paragraph", law="Testloven", paragraph="§ 1")
    assert not error
    assert (p["citation"], p["text"], p["version"]) == ("Testloven § 1", "Aktindsigt.", "Testloven")
    assert p["source"] == "https://www.retsinformation.dk/eli/Testloven"


def test_errors_tell_the_agent_what_to_do(laws):
    error, text = call("get_paragraph", law="Straffeloven", paragraph="1")
    assert error and "Available: Andenloven, Testloven" in text and "Gammelloven" not in text
    error, text = call("get_paragraph", law="Testloven", paragraph="99")
    assert error and "has no § 99" in text


def test_the_connection_cannot_write(laws):
    with mcp_server._open() as conn, pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        conn.execute("DELETE FROM law")


def test_http_needs_the_token(monkeypatch):
    monkeypatch.setenv("MCP_TOKEN", "test-token")
    headers = {"Accept": "application/json, text/event-stream"}
    # One server start per app instance, so all requests share one client.
    app = mcp_server.http_app()
    with TestClient(app.app, base_url="http://127.0.0.1:8001") as inner:
        c = TestClient(app, base_url="http://127.0.0.1:8001")
        c.portal = inner.portal
        for bad in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "test-token"}):
            assert c.post("/mcp", json=INIT, headers=headers | bad).status_code == 401
        assert c.post("/mcp", json=INIT, headers=headers | AUTH).status_code == 200
        rebound = c.post("/mcp", json=INIT, headers=headers | AUTH | {"Host": "evil.example"})
        assert rebound.status_code == 421


def test_http_refuses_to_start_without_a_token(monkeypatch):
    monkeypatch.delenv("MCP_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="MCP_TOKEN"):
        mcp_server.http_app()

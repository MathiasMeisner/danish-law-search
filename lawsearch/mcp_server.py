"""MCP server: the law as tools for an agent. No language model is called, so it costs nothing to run.

    python -m lawsearch.mcp_server            # stdio, for a local client
    python -m lawsearch.mcp_server --http     # http://127.0.0.1:8001/mcp, needs MCP_TOKEN

POST /ask (lawsearch.api) returns a finished answer written by a model. An agent that has to decide
something itself needs the text of the law instead: search_law finds candidates, and get_paragraph
gives the exact text of one paragraph before it is cited.

The database connection is read-only. The text is public law, but searching uses CPU, so over HTTP a
client token is required, and without MCP_TOKEN the server refuses to start.
"""

import argparse
import hmac
import os
import re
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field

from lawsearch import embed
from lawsearch.db import connect
from lawsearch.search import search

# The best method on the fixed question set (see README): hit@5 0.69 against 0.51 for BM25.
METHOD = "vector"
MAX_QUERY_CHARS = 500
MAX_HITS = 10
# 90% of all paragraphs are shorter than this. The longest are cut in search results, so one
# search cannot fill the agent's context. get_paragraph always gives the whole text.
MAX_HIT_CHARS = 2_000


class Hit(BaseModel):
    citation: str
    law: str
    paragraph: str
    chapter: str | None
    text: str
    truncated: bool = Field(description="True if the text is cut. Use get_paragraph for all of it.")


class Paragraph(BaseModel):
    citation: str
    law: str
    chapter: str | None
    text: str
    version: str = Field(description="Retsinformation's id of the exact version of the law.")
    source: str


server = MCPServer(
    "danish-law-search",
    instructions="Danish law, one paragraph (§) at a time. Search with search_law, then read the exact "
    "text with get_paragraph before citing it. Cite only paragraphs you have read.",
)


def _open():
    conn = connect()
    conn.read_only = True
    return conn


def _find_law(conn, law: str) -> tuple[int, str]:
    laws = conn.execute("SELECT id, name FROM law WHERE status = 'Valid' ORDER BY name").fetchall()
    for law_id, name in laws:
        if name.casefold() == law.strip().casefold():
            return law_id, name
    raise ToolError(f"Unknown law: {law}. Available: {', '.join(name for _, name in laws)}")


# "30", "§ 30", "§ 15 b", "§ 30, stk. 1, nr. 1". Anything else is refused,
# because a guess would give the agent the wrong law text to cite.
_PARAGRAPH = re.compile(
    r"\s*§?\s*(\d+)\s*([a-zæøå])?\s*(?:,?\s*(?:stk\b|nr\b|litra\b|\d+\.\s*pkt\b).*)?", re.IGNORECASE
)


def paragraph_id(text: str) -> str:
    m = _PARAGRAPH.fullmatch(text)
    if not m:
        raise ToolError(f"Not one paragraph: {text}. Write it like '30' or '§ 15 b'.")
    return m[1] + (m[2] or "").lower()


@server.tool()
def search_law(
    query: Annotated[str, Field(min_length=3, max_length=MAX_QUERY_CHARS, description="What to look for, in Danish.")],
    law: Annotated[str | None, Field(description="Only this law, e.g. 'Offentlighedsloven'. Default: all laws.")] = None,
    limit: Annotated[int, Field(ge=1, le=MAX_HITS)] = 5,
) -> list[Hit]:
    """Find paragraphs in Danish laws by meaning, best match first. Give the law when you know which one
    applies: it finds the right paragraph more often. The best match is not always the right one: read
    before you cite, and search again in the law's own words if nothing fits."""
    with _open() as conn:
        law_id = _find_law(conn, law)[0] if law else None
        # The whole ranking, then the law filter: the same measured search, not a variant of it.
        # Every search scans all the vectors anyway (526), so this costs nothing extra.
        n = conn.execute("SELECT count(*) FROM chunk").fetchone()[0]
        ranked = [chunk_id for chunk_id, _ in search(conn, query, METHOD, n)]
        rows = conn.execute(
            """SELECT c.citation, l.name, c.paragraph, c.chapter, left(c.text, %(max)s), length(c.text) > %(max)s
               FROM unnest(%(ids)s::int[]) WITH ORDINALITY AS r(id, rank)
               JOIN chunk c ON c.id = r.id JOIN law l ON l.id = c.law_id
               WHERE l.status = 'Valid' AND (%(law)s::int IS NULL OR l.id = %(law)s)
               ORDER BY r.rank LIMIT %(k)s""",
            {"ids": ranked, "law": law_id, "k": limit, "max": MAX_HIT_CHARS},
        ).fetchall()
    return [Hit(citation=c, law=n, paragraph=p, chapter=ch, text=t, truncated=cut) for c, n, p, ch, t, cut in rows]


@server.tool()
def get_paragraph(
    law: Annotated[str, Field(max_length=100, description="Name of the law, e.g. 'Forvaltningsloven'.")],
    paragraph: Annotated[str, Field(max_length=100, description="e.g. '30' or '§ 15 b'. You always get the whole §.")],
) -> Paragraph:
    """The exact, full text of one paragraph (§) of a Danish law, with the version it comes from."""
    pid = paragraph_id(paragraph)
    with _open() as conn:
        law_id, name = _find_law(conn, law)
        row = conn.execute(
            """SELECT c.citation, c.chapter, c.text, l.accession, l.eli
               FROM chunk c JOIN law l ON l.id = c.law_id WHERE l.id = %s AND c.paragraph = %s""",
            (law_id, pid),
        ).fetchone()
    if row is None:
        raise ToolError(f"{name} has no § {pid}, or it is repealed.")
    citation, chapter, text, version, eli = row
    return Paragraph(citation=citation, law=name, chapter=chapter, text=text, version=version,
                     source=f"https://www.retsinformation.dk{eli}")  # fmt: skip


class RequireToken:
    """Every HTTP request needs the client token, before anything reaches the MCP layer."""

    def __init__(self, app, token: str):
        self.app = app
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            given = dict(scope["headers"]).get(b"authorization", b"")
            # compare_digest takes the same time whether the first or last character is wrong.
            if not hmac.compare_digest(given, self.expected):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"www-authenticate", b"Bearer"), (b"content-length", b"0")]})  # fmt: skip
                await send({"type": "http.response.body", "body": b""})
                return
        await self.app(scope, receive, send)


def http_app(port: int = 8001):
    token = os.environ.get("MCP_TOKEN", "")
    if not token:
        raise RuntimeError("MCP_TOKEN is not set: refusing to start an open endpoint")
    # Host names clients may use. Stops a web page from reaching the server through DNS rebinding.
    hosts = os.environ.get("MCP_ALLOWED_HOSTS") or f"127.0.0.1:{port},localhost:{port}"
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True, allowed_hosts=[h.strip() for h in hosts.split(",")]
    )
    # Stateless: each call stands alone, so the server can restart or run in several copies.
    return RequireToken(server.streamable_http_app(stateless_http=True, transport_security=security), token)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--http", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    if not args.http:
        server.run("stdio")
        return
    import uvicorn

    app = http_app(args.port)
    embed.model()  # loaded once, before the first request
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()

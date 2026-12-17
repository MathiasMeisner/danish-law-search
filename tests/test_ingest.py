"""The ingestion job, against a separate throwaway database (lawsearch_test) with a fake embedding model.

Never touches the real data. Requires only that the Postgres container is up.
"""

import os
from pathlib import Path

import psycopg
import pytest

from lawsearch import embed, ingest
from lawsearch.db import DEFAULT_URL
from lawsearch.sources import LawSource

URL = os.environ.get("DATABASE_URL", DEFAULT_URL)
TEST_URL = URL.rsplit("/", 1)[0] + "/lawsearch_test"
LAWS = [LawSource("Testloven", "/eli/test/1"), LawSource("Prøveloven", "/eli/test/2")]


def xml(paragraphs: dict[str, str], accession: str, status: str = "Valid") -> str:
    body = "".join(
        f'<Paragraf localId="{n}"><Explicatus>§ {n}.</Explicatus><Stk><Char>{t}</Char></Stk></Paragraf>'
        for n, t in paragraphs.items()
    )
    return (
        f"<Dokument><Meta><AccessionNumber>{accession}</AccessionNumber><DocumentTitle>T</DocumentTitle>"
        f"<Status>{status}</Status></Meta><DokumentIndhold>{body}</DokumentIndhold></Dokument>"
    )


@pytest.fixture
def conn(monkeypatch):
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute("DROP DATABASE IF EXISTS lawsearch_test WITH (FORCE)")
        admin.execute("CREATE DATABASE lawsearch_test")
    c = psycopg.connect(TEST_URL, autocommit=True)
    for f in sorted(Path("db/init").glob("*.sql")):
        c.execute(f.read_text(encoding="utf-8"))
    c.embedded = []  # every text sent to the (fake) model
    monkeypatch.setattr(embed, "embed_documents", lambda texts: c.embedded.extend(texts) or [[1.0, 0.0]] * len(texts))
    yield c
    c.close()
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute("DROP DATABASE IF EXISTS lawsearch_test WITH (FORCE)")


@pytest.fixture
def source():
    """What Retsinformation 'serves', per law name. Tests change it between runs."""
    return {
        "Testloven": {str(n): f"Regel nummer {n}" for n in range(1, 11)},
        "Prøveloven": {"1": "Hund", "2": "Kat"},
    }


def run(conn, source):
    return ingest.run(conn, LAWS, lambda law: xml(source[law.name], law.name))


def ids(conn):
    return dict(conn.execute("SELECT citation, id FROM chunk").fetchall())


def last_run(conn):
    return conn.execute("SELECT id, status, embedded FROM ingest_run ORDER BY id DESC LIMIT 1").fetchone()


def test_second_run_changes_and_embeds_nothing(conn, source):
    assert run(conn, source)
    assert len(conn.embedded) == 12
    before = ids(conn)
    conn.embedded.clear()
    assert run(conn, source)
    assert conn.embedded == []
    assert ids(conn) == before
    assert last_run(conn) == (2, "done", 0)


def test_only_the_changed_paragraph_is_embedded(conn, source):
    run(conn, source)
    before = ids(conn)
    conn.embedded.clear()
    source["Testloven"]["3"] = "Helt nyt zebraindhold"
    assert run(conn, source)
    assert len(conn.embedded) == 1 and "zebraindhold" in conn.embedded[0]
    assert ids(conn) == before
    # keyword search sees the new text too
    assert conn.execute("SELECT chunk_id FROM bm25_search('zebraindhold')").fetchall() == [(before["Testloven § 3"],)]


def test_added_and_removed_paragraphs(conn, source):
    run(conn, source)
    conn.embedded.clear()
    del source["Testloven"]["4"]
    source["Testloven"]["11"] = "Ny regel"
    assert run(conn, source)
    assert len(conn.embedded) == 1
    assert "Testloven § 4" not in ids(conn) and "Testloven § 11" in ids(conn)
    chunks, vectors = conn.execute("SELECT (SELECT count(*) FROM chunk), (SELECT count(*) FROM chunk_embedding)").fetchone()
    assert chunks == vectors == 12


def test_failed_law_does_not_stop_the_others_and_only_it_is_retried(conn, source):
    fetched = []

    def get_xml(law, broken):
        fetched.append(law.name)
        if broken and law.name == "Testloven":
            raise OSError("network down")
        return xml(source[law.name], law.name)

    assert not ingest.run(conn, LAWS, lambda law: get_xml(law, True))
    assert last_run(conn)[:2] == (1, "failed")
    assert "Prøveloven § 1" in ids(conn)
    fetched.clear()
    assert ingest.run(conn, LAWS, lambda law: get_xml(law, False))
    assert fetched == ["Testloven"]
    assert last_run(conn)[:2] == (1, "done")


def test_crash_before_embedding_leaves_no_stale_vector_and_resumes(conn, source, monkeypatch):
    run(conn, source)
    source["Testloven"]["3"] = "Ny tekst"
    working = embed.embed_documents

    def crash(texts):
        raise KeyboardInterrupt  # as when the process is stopped

    monkeypatch.setattr(embed, "embed_documents", crash)
    with pytest.raises(KeyboardInterrupt):
        run(conn, source)
    chunk_id = ids(conn)["Testloven § 3"]
    stale = conn.execute("SELECT count(*) FROM chunk_embedding WHERE chunk_id = %s", (chunk_id,)).fetchone()[0]
    assert stale == 0
    assert last_run(conn)[:2] == (2, "running")

    monkeypatch.setattr(embed, "embed_documents", working)
    conn.embedded.clear()
    assert run(conn, source)
    assert len(conn.embedded) == 1
    assert last_run(conn)[:2] == (2, "done")


def test_suspicious_or_outdated_source_is_not_applied(conn, source):
    run(conn, source)
    before = ids(conn)
    full = source["Testloven"]
    source["Testloven"] = {"1": full["1"]}  # 9 of 10 paragraphs gone: a broken source, not a new law
    assert not run(conn, source)
    assert ids(conn) == before
    source["Testloven"] = full
    assert not ingest.run(conn, LAWS, lambda law: xml(source[law.name], law.name, status="Historic"))
    assert ids(conn) == before


def test_large_embedding_job_needs_a_deliberate_start(conn, source, monkeypatch):
    monkeypatch.setattr(ingest, "MAX_EMBED", 5)
    assert not run(conn, source)
    assert conn.embedded == []

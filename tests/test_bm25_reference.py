"""Proves that bm25_search in Postgres computes BM25, by comparing with an independent implementation.

The reference is the bm25s library (method "lucene", same formula as Lucene/Elasticsearch).
Both get the exact same tokens: the terms Postgres stored for each chunk. So the test checks
the scoring, which is the part we wrote, not the tokenizing, which is Postgres' own.

Requires the database to be up and loaded (python -m lawsearch.ingest).
"""

import bm25s
import pytest

from lawsearch.db import connect

K1, B = 1.2, 0.75

QUERIES = [
    "opsige lejemål varsel",
    "hvor mange ugers barsel får far",
    "aktindsigt i egen sag",
    "behandling af personoplysninger om strafbare forhold",
    "fortrydelsesret ved køb på nettet",
    "ferie med løn",
    "inhabilitet",  # a single, fairly rare term
]


@pytest.fixture(scope="module")
def conn():
    with connect() as c:
        yield c


@pytest.fixture(scope="module")
def reference(conn):
    """bm25s index over the same tokens Postgres uses, in chunk id order."""
    ids = [r[0] for r in conn.execute("SELECT id FROM chunk ORDER BY id")]
    tokens = {i: [] for i in ids}
    for chunk_id, term, tf in conn.execute("SELECT chunk_id, term, tf FROM chunk_term"):
        tokens[chunk_id].extend([term] * tf)
    corpus = [tokens[i] for i in ids]

    vocab = sorted({t for doc in corpus for t in doc})
    index_of = {t: n for n, t in enumerate(vocab)}
    retriever = bm25s.BM25(method="lucene", k1=K1, b=B)
    retriever.index(bm25s.tokenization.Tokenized(ids=[[index_of[t] for t in doc] for doc in corpus], vocab=index_of))
    return ids, index_of, retriever


def query_terms(conn, query: str) -> list[str]:
    rows = conn.execute("SELECT DISTINCT lexeme FROM unnest(to_tsvector('danish', %s))", (query,))
    return [r[0] for r in rows]


@pytest.mark.parametrize("query", QUERIES)
def test_scores_match_reference(conn, reference, query):
    ids, index_of, retriever = reference
    terms = [t for t in query_terms(conn, query) if t in index_of]
    assert terms, "query has no terms in the corpus, so it tests nothing"

    expected_all = retriever.get_scores([index_of[t] for t in terms])
    expected = sorted(
        ((ids[n], float(s)) for n, s in enumerate(expected_all) if s > 0),
        key=lambda x: (-x[1], x[0]),
    )[:10]
    actual = conn.execute(
        "SELECT chunk_id, score FROM bm25_search(%s, 10, %s, %s)", (query, K1, B)
    ).fetchall()

    assert [c for c, _ in actual] == [c for c, _ in expected]
    for (_, a), (_, e) in zip(actual, expected):
        assert a == pytest.approx(e, rel=1e-5)

"""Try a search from the command line.

    python -m lawsearch.search "hvor lang opsigelse har jeg som lejer"
    python -m lawsearch.search --method tsrank "..."
"""

import argparse
import re
import sys

from lawsearch.db import connect

# Pure question words say what kind of answer is wanted, not what the question is about.
# Postgres' Danish stop-word list keeps some of them, and since they are rare in law text,
# BM25's idf gives them high weight. Verbs like "må" and "kan" are kept on purpose:
# "må ikke" is how a law says something is forbidden.
# The list was written before measuring and is not tuned to the question set.
QUESTION_WORDS = re.compile(
    r"\b(hvornår|hvordan|hvorfor|hvad|hvem|hvilken|hvilket|hvilke)\b", re.IGNORECASE
)


def clean_query(query: str) -> str:
    return QUESTION_WORDS.sub(" ", query)

# Each method returns (chunk_id, score) best first.
METHODS = {
    "bm25": "SELECT chunk_id, score FROM bm25_search(%(q)s, %(k)s)",
    # Postgres' built-in ranking, kept as a baseline. Not BM25: no idf, no length normalization.
    # Any query word may match (OR), like BM25.
    "tsrank": """
        SELECT c.id, ts_rank(c.tsv, q) AS score
        FROM chunk c,
             to_tsquery('danish', array_to_string(tsvector_to_array(to_tsvector('danish', %(q)s)), ' | ')) AS q
        WHERE c.tsv @@ q
        ORDER BY score DESC, c.id
        LIMIT %(k)s""",
    # Semantic search: nearest vectors by cosine distance (<=>), exact scan. Score = cosine similarity.
    "vector": """
        SELECT chunk_id, 1 - (embedding <=> %(v)s::vector) AS score
        FROM chunk_embedding
        WHERE model = %(model)s
        ORDER BY embedding <=> %(v)s::vector, chunk_id
        LIMIT %(k)s""",
    # Hybrid: Reciprocal Rank Fusion of BM25 and vector. Each list gives a chunk 1 / (60 + rank),
    # and the two are summed. Only ranks are used, never raw scores, because BM25 points and cosine
    # similarity are on different scales. 60 is the standard constant (Cormack et al., 2009) and
    # 50 per list is a common depth. Both were fixed before measuring, not tuned on the question set.
    "hybrid": """
        WITH b AS (
            SELECT chunk_id, row_number() OVER (ORDER BY score DESC, chunk_id) AS r
            FROM bm25_search(%(q)s, 50)
        ), v AS (
            SELECT chunk_id, row_number() OVER (ORDER BY embedding <=> %(v)s::vector, chunk_id) AS r
            FROM chunk_embedding
            WHERE model = %(model)s
            ORDER BY embedding <=> %(v)s::vector, chunk_id
            LIMIT 50
        )
        SELECT chunk_id, sum(1.0 / (60 + r))::float8 AS score
        FROM (SELECT * FROM b UNION ALL SELECT * FROM v) AS both_lists
        GROUP BY chunk_id
        ORDER BY score DESC, chunk_id
        LIMIT %(k)s""",
}


def search(conn, query: str, method: str = "bm25", k: int = 10) -> list[tuple[int, float]]:
    params = {"q": clean_query(query), "k": k}
    if method in ("vector", "hybrid"):
        from lawsearch import embed  # loads the model only when vector search is used

        # The model gets the question as asked: question words carry meaning for it.
        params |= {"v": embed.embed_query(query), "model": embed.MODEL}
    return conn.execute(METHODS[method], params).fetchall()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("query")
    parser.add_argument("--method", choices=METHODS, default="bm25")
    parser.add_argument("-k", type=int, default=5)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to a codepage without æøå§

    with connect() as conn:
        hits = search(conn, args.query, args.method, args.k)
        if not hits:
            print("no hits")
        for rank, (chunk_id, score) in enumerate(hits, 1):
            citation, text = conn.execute("SELECT citation, text FROM chunk WHERE id = %s", (chunk_id,)).fetchone()
            preview = text.replace("\n", " ")[:110]
            print(f"{rank}. {citation}  ({score:.3f})\n   {preview}...")


if __name__ == "__main__":
    main()

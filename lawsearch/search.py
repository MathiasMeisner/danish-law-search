"""Try a search from the command line.

    python -m lawsearch.search "hvor lang opsigelse har jeg som lejer"
    python -m lawsearch.search --method tsrank "..."
"""

import argparse
import sys

from lawsearch.db import connect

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
}


def search(conn, query: str, method: str = "bm25", k: int = 10) -> list[tuple[int, float]]:
    return conn.execute(METHODS[method], {"q": query, "k": k}).fetchall()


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

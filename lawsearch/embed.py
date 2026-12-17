"""Embed every chunk with a free local model and store the vectors in Postgres.

    python -m lawsearch.embed

Resumable: only chunks without a vector for this model are embedded, so a stopped run
continues where it left off.
"""

import sys
from functools import cache

from lawsearch.db import connect

# Open model (Apache 2.0), runs locally on CPU. Its context (32k tokens) fits our longest
# paragraph (about 7,000 characters), so no paragraph is cut off before it is embedded.
MODEL = "Qwen/Qwen3-Embedding-0.6B"
BATCH = 16


@cache
def model():
    from sentence_transformers import SentenceTransformer  # heavy import, only when needed

    return SentenceTransformer(MODEL, device="cpu")


def to_pgvector(values) -> str:
    return "[" + ",".join(f"{v:.7g}" for v in values) + "]"


def embed_query(text: str) -> str:
    # The model is trained to get an instruction with the query, but not with the documents.
    return to_pgvector(model().encode(text, prompt_name="query", normalize_embeddings=True))


def embed_documents(texts: list[str]):
    return model().encode(texts, normalize_embeddings=True)


MISSING = """FROM chunk c
    WHERE NOT EXISTS (SELECT 1 FROM chunk_embedding e WHERE e.chunk_id = c.id AND e.model = %s)"""


def count_missing(conn) -> int:
    return conn.execute(f"SELECT count(*) {MISSING}", (MODEL,)).fetchone()[0]


def embed_missing(conn) -> int:
    """Embeds chunks without a vector. Returns how many. Loads the model only if there is work."""
    # A batch is padded to its longest text, so batch similar lengths.
    todo = conn.execute(f"SELECT c.id, c.text {MISSING} ORDER BY length(c.text), c.id", (MODEL,)).fetchall()
    for start in range(0, len(todo), BATCH):
        batch = todo[start : start + BATCH]
        vectors = embed_documents([text for _, text in batch])
        conn.cursor().executemany(
            "INSERT INTO chunk_embedding (chunk_id, model, embedding) VALUES (%s, %s, %s::vector)",
            [(chunk_id, MODEL, to_pgvector(v)) for (chunk_id, _), v in zip(batch, vectors)],
        )
        conn.commit()  # per batch, so a stopped run keeps what it has done
        print(f"  embedded {min(start + BATCH, len(todo))}/{len(todo)}", flush=True)
    return len(todo)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    with connect() as conn:
        print(f"{count_missing(conn)} chunks to embed with {MODEL}")
        embed_missing(conn)


if __name__ == "__main__":
    main()

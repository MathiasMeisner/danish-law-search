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


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    with connect() as conn:
        todo = conn.execute(
            """SELECT c.id, c.text FROM chunk c
               WHERE NOT EXISTS (SELECT 1 FROM chunk_embedding e WHERE e.chunk_id = c.id AND e.model = %s)
               ORDER BY length(c.text), c.id""",  # a batch is padded to its longest text, so batch similar lengths
            (MODEL,),
        ).fetchall()
        print(f"{len(todo)} chunks to embed with {MODEL}")
        for start in range(0, len(todo), BATCH):
            batch = todo[start : start + BATCH]
            vectors = model().encode([text for _, text in batch], normalize_embeddings=True)
            conn.cursor().executemany(
                "INSERT INTO chunk_embedding (chunk_id, model, embedding) VALUES (%s, %s, %s::vector)",
                [(chunk_id, MODEL, to_pgvector(v)) for (chunk_id, _), v in zip(batch, vectors)],
            )
            conn.commit()  # per batch, so a stopped run keeps what it has done
            print(f"  {min(start + BATCH, len(todo))}/{len(todo)}", flush=True)


if __name__ == "__main__":
    main()

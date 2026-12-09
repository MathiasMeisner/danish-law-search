# danish-law-search

Search and question answering over Danish law (Retsinformation), built to measure what actually works:

- keyword search with BM25
- semantic search (embeddings with pgvector)
- hybrid of the two

on a fixed set of questions, with answers that cite the paragraph they come from.

**Status:** work in progress. Results will be added here as they are measured.

## Run locally

Requires Python 3.12+ and Docker.

```
cp .env.example .env
python -m venv .venv
.venv/Scripts/activate          # Windows; on macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
docker compose up -d --wait
python -m lawsearch.check_db     # smoke test: Postgres and pgvector
python -m lawsearch.fetch        # downloads the laws in data/laws.json
python -m lawsearch.ingest       # splits them into paragraphs and loads Postgres
python -m lawsearch.search "hvor lang opsigelse har en lejer"
pytest                           # needs the loaded database
```

## BM25

BM25 is computed inside Postgres ([db/init/03_bm25.sql](db/init/03_bm25.sql)): term statistics as materialized views, scoring as a SQL function. It follows the formula used by Lucene and Elasticsearch. Tokenizing (lower-casing, stop words, Danish stemming) is Postgres' own `danish` configuration.

To show it is BM25 and not something similar, [tests/test_bm25_reference.py](tests/test_bm25_reference.py) compares every top-10 score with an independent implementation ([bm25s](https://github.com/xhluca/bm25s), Lucene method) on the same tokens. The test has been seen failing when the formula is broken on purpose.

At this size (526 paragraphs) a hand-written BM25 is enough. At millions of documents I would use a search engine built for it (Elasticsearch/OpenSearch, or a Postgres extension such as ParadeDB).

## Source

Legal texts are fetched from [Retsinformation](https://www.retsinformation.dk) as XML. They are not stored in this repository.

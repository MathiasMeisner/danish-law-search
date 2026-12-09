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
pip install -e .
docker compose up -d --wait
python -m lawsearch.check_db     # smoke test: Postgres and pgvector
python -m lawsearch.fetch        # downloads the laws in data/laws.json
python -m lawsearch.ingest       # splits them into paragraphs and loads Postgres
```

## Source

Legal texts are fetched from [Retsinformation](https://www.retsinformation.dk) as XML. They are not stored in this repository.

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
pip install -e ".[embed]"         # local embedding model (PyTorch, CPU)
python -m lawsearch.embed        # embeds every paragraph (resumable; slow on CPU)
python -m lawsearch.search "hvor lang opsigelse har en lejer"
python -m lawsearch.evaluate     # measure retrieval on the fixed question set
pytest                           # needs the loaded database
```

## BM25

BM25 is computed inside Postgres ([db/init/03_bm25.sql](db/init/03_bm25.sql)): term statistics as materialized views, scoring as a SQL function. It follows the formula used by Lucene and Elasticsearch. Tokenizing (lower-casing, stop words, Danish stemming) is Postgres' own `danish` configuration.

To show it is BM25 and not something similar, [tests/test_bm25_reference.py](tests/test_bm25_reference.py) compares every top-10 score with an independent implementation ([bm25s](https://github.com/xhluca/bm25s), Lucene method) on the same tokens. The test has been seen failing when the formula is broken on purpose.

At this size (526 paragraphs) a hand-written BM25 is enough. At millions of documents I would use a search engine built for it (Elasticsearch/OpenSearch, or a Postgres extension such as ParadeDB).

## Measurement

[eval/questions.jsonl](eval/questions.jsonl) holds 61 questions in everyday Danish, each with the paragraph(s) that answer it. The set is fixed, so methods can be compared on equal terms. hit@k is the share of questions with a correct paragraph in the top k; MRR rewards finding it high up.

| method | hit@1 | hit@5 | hit@10 | MRR |
|---|---|---|---|---|
| BM25 | 0.26 | 0.51 | 0.51 | 0.35 |
| ts_rank (Postgres built-in) | 0.21 | 0.39 | 0.52 | 0.29 |
| vector (Qwen3-Embedding-0.6B, local) | 0.38 | 0.69 | 0.80 | 0.51 |
| hybrid (BM25 + vector, RRF k=60) | 0.36 | 0.59 | 0.77 | 0.47 |

Pure question words ("hvornår", "hvordan") are removed from the query first. BM25 wins when the question uses the law's own words (hit@5 1.00 vs 0.67 on those 15 questions). Both fail when it does not (hit@5 0.35 and 0.30 on 46 questions): "sige op" never matches "opsigelse". Semantic search closes much of that gap: hit@5 0.61 on the everyday-words questions, against 0.35 for BM25, while staying close on the law's own words (0.93). Standard hybrid search (Reciprocal Rank Fusion) did worse than vector alone: BM25 is weak on most of these questions, and equal-weight fusion lets its noise push good vector hits down. See [AGENT-LOG.md](AGENT-LOG.md) for the analysis.

## Source

Legal texts are fetched from [Retsinformation](https://www.retsinformation.dk) as XML. They are not stored in this repository.

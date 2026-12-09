# danish-law-search

Search and question answering over Danish law (Retsinformation), built to measure what actually works:

- keyword search (PostgreSQL full-text, Danish configuration)
- semantic search (embeddings with pgvector)
- hybrid of the two

on a fixed set of questions, with answers that cite the paragraph they come from.

**Status:** work in progress. Results will be added here as they are measured.

## Run locally

Requires Node 22+ and Docker.

```
cp .env.example .env
npm install
npm run db:up
npm run db:check
npm run fetch    # downloads the laws in data/laws.json
npm run ingest   # splits them into paragraphs and loads Postgres
```

## Source

Legal texts are fetched from [Retsinformation](https://www.retsinformation.dk) as XML. They are not stored in this repository.

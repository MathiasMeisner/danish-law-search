# Agent log

How this project was built with an AI coding agent (Claude Code). Short entries, written when something is worth telling. Mistakes and interventions matter more than successes.

Format: task · what the agent did and how it was verified · where the human stepped in and why · what changed afterwards.

---

## 2026-12-09 · Choosing the project and the source

- **Goal:** Learn and show retrieval (keyword, embeddings, hybrid), measured, plus running it live with tracing and a cost cap.
- **Human:** Chose Retsinformation as the source. Danish text and exact references (paragraph numbers) make the keyword-vs-embeddings comparison interesting. Asked up front about cost, after a previous project where agent-loop evals were expensive.
- **Agent:** Kept costs down by design: retrieval evals use no model, embeddings are made once, an answer is one model call, not a loop.
- **Agent, checking the source:** Fetched one law (forvaltningsloven) as XML by adding `/xml` to its address. The structure is clean (chapter → paragraph → stk.), so chunks can follow the law's own paragraphs. Found that the fetched version had an end date (in force until 2026-12-08). Laws exist in several versions, so the system must pick the one in force.
- **Changed:** Written into CLAUDE.md as architecture rules (one chunk per §, validity dates).

## 2026-12-09 · Step 0: skeleton

- **Agent:** Created the TS project, Docker Compose with Postgres 17 + pgvector, `.env.example`, README stub, CLAUDE.md and a DB smoke test (`npm run db:check`). Verified: `npm install` and `tsc --noEmit` clean.
- **Verification gap, then closed:** `docker compose up` first failed because Docker Desktop was not running. The step was left open instead of called done. After Docker was started: container healthy, smoke test from the host returned PostgreSQL 17.12 and pgvector 1.0.0.

## 2026-12-09 · Step 1: fetch, split into paragraphs, load

- **Agent corrected its own earlier claim:** The "end date" in the first law's XML did not mean the version had expired. The site's search API marks it as current (`isHistoryFlag: false`) and the XML says `Status: Valid`. The field looks like a snapshot date, not an expiry. The version rule in CLAUDE.md still stands, but it is checked on `Status`, not on that field.
- **Agent:** Looked up the current version of ten laws through the site's search. Seven matched exactly and were kept. Three searches (funktionærloven, købeloven, ansættelsesbevisloven) returned unrelated documents, so they were left out rather than guessed. Fetch script downloads one at a time with a pause. Parser splits each law into one chunk per paragraph (§), with chapter and citation, and skips annexes, footnotes, amendment-commencement notes and repealed paragraphs ("(Ophævet)", "(Udelades)"). Citations follow the law's own form ("§ 9 a", not the internal id "9a").
- **Verified:** Paragraph counts match the XML (forvaltningsloven 46 of 46; forbrugeraftaleloven 41 of 43, the other 2 are in an annex). No duplicate paragraphs per law. Ingest run twice gives the same result (replaced, not doubled). 526 paragraphs in total. No repealed paragraphs in the database.
- **First look at keyword search, and why it must be measured:** Postgres' Danish stemmer turns "opsige" into `ops` but "opsigelse" into `opsig`, so the two forms do not match. Searching "opsige lejemål varsel" with all words required returned nothing. With any word allowed, the top hit was forbrugeraftaleloven, not the tenancy law's rules on termination. Not fixed on purpose: this is the baseline that embeddings and hybrid search will be measured against.
- **Open:** Some paragraphs only make sense with their chapter ("Dette kapitel kan ikke fraviges"). Whether to add the chapter heading to the searchable text is a decision for the eval set to settle.

## 2026-12-09 · Switch from TypeScript to Python

- **Human:** Decided to switch to Python before more code was written. Reason: retrieval tooling (local embedding models, reference BM25 implementations, eval tools) is strongest in Python, and the language set across projects becomes more complete.
- **Agent:** Rewrote fetch, parse and ingest in Python (standard library XML parser, psycopg). Postgres, schema and decisions unchanged.
- **Verified the rewrite is faithful:** Before deleting the TypeScript code, saved an md5 fingerprint over every loaded paragraph (law, id, chapter, citation, text). After loading with Python: same 526 paragraphs, same fingerprint.
- **Bug found by verification:** A refetched file did not match the original byte for byte. Python wrote the XML as text, and on Windows that turned the source's `\r\n` into `\r\r\n`. Parsing hid it, since the XML parser ignores the extra character. Fixed by storing the downloaded bytes as served. Refetch now identical.

## 2026-12-09 · Step 2: real BM25 in Postgres

- **Human:** Required real BM25, not "something similar", after the agent pointed out that Postgres' built-in `ts_rank` is not BM25 (no idf, no length normalization).
- **Agent:** Built BM25 in Postgres: three materialized views (term frequency per chunk, chunk length, document frequency per term) and a SQL function `bm25_search`. Tokenizing stays Postgres' Danish configuration. Kept `ts_rank` as a baseline method. Added `python -m lawsearch.search` to try queries by hand.
- **How it is proven:** A test compares our top-10 chunks and scores with bm25s (Lucene method), an independent implementation, fed the exact same tokens. So it checks the scoring, which is ours, not the tokenizing.
- **Mistake caught by the test:** The first run failed on every query: same ranking, but our scores were exactly 2.2 times higher. 2.2 is k1 + 1. The agent had read the wrong function in the reference code and assumed the textbook formula. Lucene dropped the (k1 + 1) factor in version 8 because it scales all scores equally. Fixed to follow Lucene exactly, rather than adjusting the test.
- **Seen failing on purpose:** With idf removed, all 7 queries fail. With term frequency ignored, 6 of 7 fail (the seventh query is a single rare word that occurs once per paragraph, so tf does not matter there). Restored: 7 of 7 pass.
- **Also fixed:** Some laws use non-breaking spaces ("§\xa028"), which made citations look different. Normalized in the parser.
- **First impression, not a result:** On "opsige lejemål varsel", BM25 puts the tenancy law's § 169 (the tenant's right to terminate) first. `ts_rank` puts the consumer contracts law first. One query proves nothing. The eval set decides.

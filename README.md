# danish-law-search

Search and question answering over Danish law (Retsinformation), built to measure what actually works:

- keyword search with BM25
- semantic search (embeddings with pgvector)
- hybrid of the two

on a fixed set of questions, with answers that cite the paragraph they come from.

Two short write-ups: [Where the answer comes from](docs/how-it-is-built.md) (how it is built and what is guarded) and [A check that could not tell a weak model from a strong one](docs/what-measuring-showed.md) (what measuring found).

## Run locally

Requires Python 3.12+ and Docker.

```
cp .env.example .env
python -m venv .venv
.venv/Scripts/activate          # Windows; on macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
docker compose up -d --wait
python -m lawsearch.check_db     # smoke test: Postgres and pgvector
pip install -e ".[embed]"         # local embedding model (PyTorch, CPU)
python -m lawsearch.ingest       # fetches the laws in data/laws.json and loads Postgres
                                 # (first time: exits 1 and asks for the next line)
python -m lawsearch.embed        # first time only: embeds every paragraph (resumable; slow on CPU)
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

## Answers and tracing

`python -m lawsearch.answer "..."` finds five paragraphs and asks Gemini to answer from them only, with citations (needs `GEMINI_API_KEY` in `.env`).

Faithfulness on 10 fixed questions, read against the source text ([eval/](eval/)). Same sources and prompt for both models:

| model | correct | partly | wrong | fully right when retrieval found the paragraph |
|---|---|---|---|---|
| Gemma 3 4B (local) | 2 | 6 | 2 | 1 of 8 |
| Gemini 3.6 Flash (API) | 9 | 1 | 0 | 7 of 8 |

Both abstained correctly where retrieval missed, except Gemma once. The automatic citation check scored both models 8 of 8, so it could not tell them apart; reading the answers could.

Every question leaves one row in the table `trace`, also when it fails: the sources found and their similarity, time for search and model, retries and why, tokens (hidden thinking tokens separately), cost at list price, and the automatic citation checks. `python -m lawsearch.trace` shows totals and the latest questions, `--show ID` shows everything about one. Set `TRACE_CONTENT=0` to leave out the question and the answer.

## API and safeguards

`lawsearch/api.py` serves `POST /ask` (FastAPI). It is not hosted anywhere; it shows what an LLM endpoint needs before it is exposed:

| risk | safeguard |
|---|---|
| anyone can call it | a client token is required; without `API_TOKEN` the server will not start |
| one request costs a lot | question at most 500 characters, answer at most 4,096 tokens, so one call has a known worst-case cost |
| many requests | rate limit per client (5 a minute, 100 a day) |
| the bill grows anyway | daily budget in dollars, checked against the trace table *before* the model is called, using the worst case |
| a model with unknown price | refused at start, since its cost cannot be checked |
| errors leak internals | the client gets a trace id; details stay in the trace |

Each safeguard has a test, and each test was seen failing with the safeguard removed. Known limits: the rate limit lives in memory (one process); concurrent requests can exceed the budget by at most one worst-case call each.

```
python -m pip install -e ".[api]"
uvicorn lawsearch.api:app                 # needs API_TOKEN and GEMINI_API_KEY in the environment
```

## MCP server for agents

`/ask` returns a finished answer. An agent that has to decide something itself needs the text of the law, so `lawsearch/mcp_server.py` offers the search as two tools ([MCP](https://modelcontextprotocol.io)). No language model is called.

| tool | gives |
|---|---|
| `search_law(query, law?, limit?)` | the best paragraphs by vector search, in one law or all |
| `get_paragraph(law, paragraph)` | the exact text of one §, with the version of the law and a link. A reference it cannot read for certain ("§§ 28 og 29") is refused, not guessed |

Over HTTP a client token is required (`MCP_TOKEN`), unknown host names are refused, and the database connection is read-only. Each safeguard has a test, and each test was seen failing with the safeguard removed.

**Measured on 14 questions** an agent could ask when it handles a request for access to documents ([eval/access-questions.jsonl](eval/access-questions.jsonl), written before measuring), vector search:

| searching | hit@1 | hit@5 |
|---|---|---|
| all seven laws | 0.21 | 0.64 |
| only the right law | 0.43 | 0.86 |

So the tool tells the agent to name the law when it knows which one applies. Two questions still miss: "CPR-nummer" (the law says "private forhold" and never mentions CPR numbers) and a neighbour's private matters. With 14 questions, one question moves the result by 0.07, so BM25 and hybrid (0.79 and 0.86 in the right law) cannot be told apart from vector here.

```
python -m pip install -e ".[embed,mcp]"
python -m lawsearch.mcp_server            # stdio
python -m lawsearch.mcp_server --http     # http://127.0.0.1:8001/mcp
python -m lawsearch.evaluate --questions eval/access-questions.jsonl --one-law
```

## Keeping the laws up to date

`python -m lawsearch.ingest` can be run again at any time, for example on a schedule. It fetches each law, compares every paragraph with what is stored, and changes only what differs. Unchanged paragraphs keep their embeddings, which are the slow part.

- **Resumable:** each law is saved in one transaction together with its checkpoint. A stopped or partly failed run continues with the laws that are missing.
- **No stale vectors:** when a paragraph's text changes, its old embedding is deleted in the same transaction.
- **Guards:** a law that would lose more than 20% of its paragraphs is not applied, a law no longer in force is reported, and more than 50 new embeddings needs a deliberate start.
- **History:** `--history` shows what each run changed and what failed.

Known limit: a new consolidated version of a law gets a new address at Retsinformation. The job does not find that address; it reports the law once the old version is no longer marked valid, and `data/laws.json` is then updated by hand.

## How this was built

Built with an AI coding agent (Claude Code). The agent wrote the code, tests and measurements. A human decided what to build, what was good enough, and when the agent was heading the wrong way. [AGENT-LOG.md](AGENT-LOG.md) records each step: what the agent did, how it was checked, where it was wrong, and where the human stepped in. [CLAUDE.md](CLAUDE.md) holds the rules the agent works by. Most were added after a step showed they were needed.

Some of the places where the human changed the course:

- The agent started embedding all 526 paragraphs at once, which took a long time on a CPU. The human asked whether all of it was needed to answer the question at hand. The rule since: try the cheapest version that still answers the question first.
- The agent asked the human to judge whether answers were legally correct. The human pointed out that this needs legal training. The check became one anyone can do: does the answer say what its source says.
- The agent had chosen a small local model to write the answers, partly for what it would teach. The human asked why a project meant to show real practice used a model companies rarely use for this. The agent's recommendation was wrong, and the answers moved to an API model. That change is what the second write-up is about.
- The agent proposed hosting a public version. The human asked what that would add, given that the aim is to show the work, not to run a service. The result was the safeguards, built and tested, without the hosting.

The agent also made mistakes the measurements caught: a citation parser that missed a format and counted correct citations as wrong, and an evaluation that lost its answers because it only saved them at the end.

## Source

Legal texts are fetched from [Retsinformation](https://www.retsinformation.dk) as XML. They are not stored in this repository.

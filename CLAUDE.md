# CLAUDE.md

Rules for AI agents working in this repo. Keep it short. Add a rule when a mistake shows one is needed, and log why in AGENT-LOG.md.

## What this is
Search and question answering over Danish law from Retsinformation. The point is measured retrieval: compare keyword search, embeddings and hybrid on a fixed question set, then answer with citations. Portfolio project: must be correct, measured and honest, not feature-rich. It should show what an AI engineer does, end to end and done properly (retrieval, answers, evals, ingestion, tracing and cost, deployment), but it does not need to be a perfect product.

## Architecture rules
- Everything lives in PostgreSQL: full-text search with the Danish configuration, and pgvector for embeddings.
- One chunk per paragraph (§), with its citation (law, §, stk.) stored next to it.
- Only the version of a law that is in force counts. Store validity dates and filter on them.
- An answer is one model call over retrieved chunks, not an agent loop. Every claim must cite a chunk.
- This is a learning project, not a product. Choose the smallest setup that still gives an honest comparison (same corpus and question set for every method). Before a slow or heavy step, offer the cheaper variant first (a subset, a smaller model). Completeness can be added later if it is ever needed.
- Prefer the simple solution. No new dependency or abstraction without a stated reason.

## Measurement rules
- No claim about search quality without a number from the eval set. Retrieval evals use no model and cost nothing.
- Keep the question set fixed between runs. Change it only on purpose, and log why.
- Look outside before each major step (new retrieval method, hybrid, answering): read how others built it and where it failed for them (practitioner threads, docs, papers). Treat what you find as ideas to test, not truths. Log what was taken and what was rejected, and why.
- Use what companies use. Free where it is realistic (embeddings, Postgres, retrieval evals). The answering model is an API model, as in most real systems: small spend, a cost estimate first, the human's explicit yes, and a hard spending cap. A local model is fine as an extra comparison, not as the main path.
- Do not spend money on exhaustive measurement. A small, fixed, honest sample is enough for paid runs.

## Working rules
- The agent may run git (init, add, commit). Short commit messages, no Co-Authored-By trailer. Push needs a remote the human has set up. Never rewrite history without asking.
- When changing code: name the file and function first. Keep changes small and in scope.
- Python 3.12, standard library first. Run modules with `python -m lawsearch.<module>` from the repo root, in `.venv`.
- Verify before claiming done: tests, and for DB work a real run against Postgres from the host.
- Everything in this repo is written as if public: English, no personal details. Never commit secrets.
- Respect the source: fetch politely (one request at a time), and do not commit downloaded documents.

## Agent log
After anything worth telling (a decision, a mistake, an intervention), add a short entry to AGENT-LOG.md: what the agent did, how it was verified, where the human stepped in and why, what changed afterwards.

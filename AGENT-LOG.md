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

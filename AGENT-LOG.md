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

## 2026-12-09 · Step 3: fixed question set and first measurement

- **Agent:** Wrote 61 questions in a citizen's own words, each with the paragraph(s) that answer it, checked against the full paragraph text (`eval/questions.jsonl`). Each question is labelled `wording` (15: uses the law's own key word, e.g. "depositum") or `paraphrase` (46: everyday words, e.g. "CPR-nummer" where the law says "personnummer"). The labels are the agent's judgement. The set is fixed: it is not changed to make a method look better.
- **Agent:** Added `python -m lawsearch.evaluate`. It reports hit@1/5/10 (share of questions with a correct paragraph in the top k) and MRR (how high the first correct paragraph is, on average). No model calls, no cost.
- **Result (baseline):**

  | method | hit@1 | hit@5 | hit@10 | MRR |
  |---|---|---|---|---|
  | BM25 | 0.26 | 0.48 | 0.49 | 0.34 |
  | ts_rank | 0.21 | 0.41 | 0.54 | 0.30 |

  On `wording` questions BM25 is clearly better (hit@5 0.93 vs 0.60). On `paraphrase` questions both are poor (hit@5 0.33 vs 0.35), and ts_rank finds more in the top 10.
- **Why, found by looking at the misses, not guessed:** (1) Postgres' Danish stop-word list does not include question words like "hvornår" (in 20 of 526 paragraphs), "hvordan" (7) or "får" (14). In law text they are rare, so BM25's idf gives them high weight, and paragraphs that happen to contain "hvornår" outrank the topic. ts_rank has no idf, so it is hurt less. (2) Vocabulary mismatch: "sige op" never matches "opsigelse", "tvillinger" is not in the laws at all. Only a method that matches meaning can fix (2).
- **Not fixed yet on purpose:** Removing question words from the query is the obvious next change. It will be measured against this baseline on the same set.

## 2026-12-10 · Step 4: remove question words from the query

- **Agent:** Strips pure question words (hvornår, hvordan, hvorfor, hvad, hvem, hvilken, hvilket, hvilke) from the query before searching, for both methods. "Må" and "kan" are kept on purpose: "må ikke" is how a law says something is forbidden. "Får" is kept too: it is a verb, not a question word. The list was written before measuring and has not been tuned to the question set.
- **Prediction before measuring:** a small gain, not a jump, because the main problem is different words for the same thing.
- **Result, same 61 questions:**

  | method | hit@1 | hit@5 | hit@10 | MRR |
  |---|---|---|---|---|
  | BM25 before | 0.26 | 0.48 | 0.49 | 0.34 |
  | BM25 after | 0.26 | 0.51 | 0.51 | 0.35 |
  | ts_rank before | 0.21 | 0.41 | 0.54 | 0.30 |
  | ts_rank after | 0.21 | 0.39 | 0.52 | 0.29 |

  BM25 now finds every `wording` question in the top 5 (was 14 of 15). `paraphrase` stays low (0.35). ts_rank lost slightly, which fits: it has no idf, so the question words were never its problem. Kept, because it fixes a known flaw in BM25 and costs nothing.
- **Verified:** BM25 reference test still 7 of 7 (it tests the scoring function directly, which is unchanged).

## 2026-12-10 · Outside input before embeddings

- **Human:** Brought a practitioner thread (r/Rag, about 8 months old) about hybrid search that still performed poorly: BM25 + pgvector + a reranker, around 57-60% accuracy on product data.
- **What it confirmed:** Build the measurement before the search: the thread's author had a number but no fixed question set, so changes could not be compared. Combine with Reciprocal Rank Fusion, not a weighted sum of raw scores: BM25 and cosine scores live on different scales, so a 0.6/0.4 sum is fragile.
- **What it added, as ideas to test later:** A reranker cannot fix retrieval that missed the right chunk. Hybrid can lose to vectors alone, so it must be measured, not assumed. One embedding over a long text dilutes its meaning, so long paragraphs may be missed more often. Possible experiments after hybrid, all with free local models: HyDE or query rewriting (aimed at the everyday-words gap), a local reranker, filtering by law.
- **Rejected:** A tool recommendation in the thread that read as self-promotion.
- **Rule added (human's request):** Look outside before each major step, treat it as ideas to test, and log what was taken and rejected.

## 2026-12-11 · Step 5: semantic search with a free local model

- **Outside look first (new rule):** Danish benchmark results (late 2025) favour multilingual-e5-large-instruct; 2026 retrieval leaderboards favour Qwen3-Embedding. e5 reads about 512 tokens, which would cut off our longest paragraphs (up to 7,136 characters, 39 over 2,000). Chose Qwen3-Embedding-0.6B (Apache 2.0, long context), so no paragraph is cut. e5 stays a candidate for a later comparison.
- **Agent:** Added a `chunk_embedding` table (one vector per chunk per model, so models can sit side by side), `python -m lawsearch.embed` (resumable, commits per batch) and a `vector` search method (cosine distance, exact scan: no index needed at 526 chunks).
- **Mistake, caught by checking progress:** The first run batched chunks in id order. A batch is padded to its longest text, so one 7,000-character paragraph made all 16 in its batch expensive: after 10 minutes of full CPU, no new batch had been saved. Fixed by ordering by length. The rest finished in minutes. The run had also been cut off once by a session ending; it resumed where it stopped, as designed.
- **Human stepped in:** Asked whether all of this was needed for the goal. Rule added to CLAUDE.md: this is a learning project; offer the cheaper variant (subset, smaller model) before a slow step. Long paragraphs were kept here, because four of them are answers in the question set.
- **Result, same 61 questions:**

  | method | hit@1 | hit@5 | hit@10 | MRR |
  |---|---|---|---|---|
  | BM25 | 0.26 | 0.51 | 0.51 | 0.35 |
  | ts_rank | 0.21 | 0.39 | 0.52 | 0.29 |
  | vector (Qwen3-Embedding-0.6B) | 0.38 | 0.69 | 0.80 | 0.51 |

  On `paraphrase` questions vector nearly doubles BM25 (hit@5 0.61 vs 0.35). On `wording` questions they are even (BM25 1.00, vector 0.93 at hit@5). The everyday-words gap was the main problem, and meaning-based search closes much of it.
- **Still missed by vector (12):** several tenancy questions ("smide mig ud", "sige op", "komme ind i min lejlighed") and "tvillinger". BM25 finds some of these. That is the case for hybrid, which is next and will be measured, not assumed.
- **Noticed:** The model loads in bfloat16, which the library warns can be slow on CPU. Probably part of why embedding was slow. Not changed: vectors are already made, and queries use the same setting.

## 2026-12-11 · Step 6: hybrid search (RRF)

- **Outside look first:** k = 60 is a convention from Cormack et al. (2009), not a value tuned for any one collection. The failure mode practitioners describe: at k = 60 the top ranks are flattened, so one list's strong hit can be pushed down by documents both lists rank in the middle. The r/Rag thread already warned that hybrid can lose to vectors alone.
- **Agent:** Added a `hybrid` method in SQL: top 50 from BM25 and top 50 from vector, each chunk gets 1 / (60 + rank) per list, summed. Ranks only, never raw scores. Settings fixed before measuring.
- **Verified:** For one question, recomputed the fusion by hand in Python from the two lists: same top 10 as the SQL.
- **Result, same 61 questions:**

  | method | hit@1 | hit@5 | hit@10 | MRR |
  |---|---|---|---|---|
  | BM25 | 0.26 | 0.51 | 0.51 | 0.35 |
  | vector | 0.38 | 0.69 | 0.80 | 0.51 |
  | hybrid (RRF) | 0.36 | 0.59 | 0.77 | 0.47 |

  Hybrid loses to vector alone. It wins back the `wording` questions (hit@5 1.00 vs 0.93) but loses more on `paraphrase` (0.46 vs 0.61).
- **Why, from one example:** "Må kommunen bruge mit CPR-nummer?" Vector puts the right paragraph at 6. BM25 has it at 50: the law says "personnummer", so BM25's list is mostly noise. RRF trusts both lists equally, so the noise pushes the answer down to 12. Plain RRF helps when both methods are decent. Here BM25 is weak on most questions (everyday words), so it drags vector down.
- **Not tuned on purpose:** Giving BM25 less weight would likely help, but choosing the weight on these 61 questions and reporting the score on the same 61 would overstate it. Doing it honestly needs a split: tune on one part, report on the other. Current best is vector alone.

## 2026-12-11 · Step 7: answers with citations (local model)

- **Outside look first:** Small models cite worse as the context grows (a practitioner with Gemma 3 4B), so few and short sources. Explicit rules work better than "stay grounded". Research: automatic faithfulness metrics are not reliable alone, and metrics can reward fluent answers with invented citations over honest abstention. So a human must read a sample.
- **Human:** Approved installing Ollama and Gemma 3 4B (free, local). Runs fully on the machine's GPU.
- **Agent:** `python -m lawsearch.answer`: top 5 vector sources, numbered, one model call, rules in the system prompt (cite numbers only, never invent a source, fixed sentence when the sources do not answer). `--eval` runs 10 fixed questions (every 6th in the set) and writes `eval/answers.md` for human review. Measured on two levels: did retrieval find a correct paragraph, and did the answer cite it.
- **Caught before it produced numbers:** Ollama's default context is 4,096 tokens and longer prompts are cut without warning. Five long paragraphs can exceed that. Set to 16,384, and the code now fails loudly if a prompt fills the window.
- **Mistake in the agent's own measurement:** The model writes citations like "[3, stk. 1, pkt. 2]", which the first parser did not read, so two correct citations counted as wrong. Fixed with a test of the formats seen.
- **Result, 10 questions:** retrieval found a correct paragraph in 8. In all 8, the answer cited it. No invented source numbers. Where retrieval missed (2), the model abstained once and answered anyway once.
- **What the numbers do not show, from reading the answers:** Citing the right paragraph is not the same as answering correctly. One answer says it cannot answer and then answers. One (where retrieval missed) gives a fluent but empty answer instead of abstaining. Several add a sentence from an unrelated source. Human verdicts go in `eval/answers.md`.
- **Finding:** Temperature 0 did not give identical answers: 6 of 10 changed wording between two runs, probably GPU arithmetic. So one run of an answer eval is a sample, not a fixed result.

## 2026-12-11 · Step 7b: reading the answers

- **Human stepped in:** Said he cannot judge legal correctness, and he is right: that needs a domain expert. Agreed to judge something a non-expert can check instead, faithfulness: does the answer say what the source text says? Four questions per answer: is each claim in the cited source, does it answer the question, is anything unrelated added, is an "if" turned into a certainty. The human asked the agent to do the check.
- **Result:** 2 correct (one is a correct abstention), 6 partly, 2 wrong. The automatic numbers said "cites a correct paragraph: 8 of 8". Read by a person, 1 of those 8 is fully right.
- **Errors seen, by kind:** unrelated sources mixed in (4), a claim pinned to the wrong source (2), an "if" turned into a flat answer (1), a claim not in any source (1), the key sentence left out (1), answering instead of abstaining when retrieval missed (1).
- **Lesson:** Citation checks catch invented sources, not wrong answers. The gap between 8/8 and 1/8 is the main finding of this step.

## 2026-12-11 · Course correction: use what companies use

- **Human stepped in:** Asked why the project uses a small local model that companies rarely use for answering. The agent had recommended local partly for learning value; for the answering model that was the wrong call. Most real systems use a large model through an API.
- **Decision (human):** The project should show what an AI engineer does, properly and end to end, but it does not need to be perfect, and money should not go to exhaustive measurement. The answering model becomes an API model with a cost estimate and a spending cap. Embeddings and retrieval evals stay free and local.
- **Cleaned up:** Ollama and the Gemma model removed from the machine on the human's request. The embedding model stays: search needs it. `lawsearch/answer.py` still calls Ollama until it is switched to an API.
- **Rules updated** in CLAUDE.md accordingly.

## 2026-12-17 · Step 8: answers through the Gemini API (in progress)

- **Human:** Chose Gemini's free tier and created a key in its own project without billing. The existing project had billing on, and the tier follows the project, not the key.
- **Agent:** Switched only the model call. Sources, prompt and checks are unchanged, so the comparison with Gemma is about the model. Token use is recorded, including hidden thinking tokens.
- **What an API does that a local model does not:** overloaded (503), no reply at all (timeout), and a spent daily quota (429; 20 requests per model per day here). The first two runs lost their answers because results were only written at the end. Now each answer is saved as it arrives and a rerun continues, temporary errors are retried, and a spent daily quota stops at once, because retrying cannot help.
- **Status:** 2 of 10 answers saved. No comparison yet. One interrupted run showed retrieval misses answered with an abstention in both cases, but those answers were not saved, so that is not counted as a result.

## 2026-12-17 · Step 9: ingestion as a job

- **Human:** Agreed to build it while the Gemini quota resets, on one condition: the slow embedding of all 526 paragraphs must not be repeated.
- **Problem:** The old ingest deleted and re-created every paragraph, and the embeddings were deleted with them. It also never noticed a changed law, because downloaded files were skipped.
- **Looked outside first (one search, summaries only):** Taken: update only what changed, let deletions reach the embeddings, make reruns harmless. Rejected for now: a stored content hash. The old text is already in the database, so the job compares the text itself. A change of embedding model is covered too, since vectors are stored per model.
- **Built:** per-paragraph comparison, one transaction per law including its checkpoint, run history, a lock against two jobs at once, and guards against a broken source and against starting a long embedding run by accident.
- **Tested** on a separate throwaway database with a fake model (7 tests). Three safeguards were broken on purpose, and each time a test failed.
- **Result on the real data:** run against Retsinformation, 526 paragraphs unchanged, 0 embedded, 9 seconds. A checksum of all embeddings is identical before and after. On a copy of the database with one paragraph altered: 1 changed, 1 embedded, 19 seconds including loading the model.
- **Known limit:** the job does not discover the address of a new consolidated version of a law. It reports the law when the old one is no longer valid.

## 2026-12-17 · Step 10: tracing

- **Why:** When an answer is wrong, slow or expensive, you need to see what happened: was the right paragraph found, what did the model do, what did it cost.
- **Looked outside first** (OpenTelemetry's conventions for AI calls, search summaries only). Taken: model, tokens, time, thinking tokens counted separately, and that storing the text of questions should be a choice, since users may write personal things. Rejected for now: the OpenTelemetry library and a separate tracing service. One Postgres table is enough for one model call per question. With several steps per question or several services, a standard tool would be the better choice.
- **Price:** read on Google's own pricing page, not from blogs (one price site had half the real price). It doubles on 1 January 2027, so prices are stored with a start date. An unknown model gives no price instead of a guess.
- **Tested** with a fake API (7 tests, no quota used): success, retries, failure, cut-off answer, content left out, and that a broken trace table does not cost the user the answer. A real call hit the spent daily quota and was traced as a failure, with the five sources it had found. No successful real call has been traced yet.
- **First cost figure, 2 answers only:** about $0.009 per answer at list price. Most of it is output, including hidden thinking tokens, not the paragraphs we send.
- **Free tier:** Google may use the content to improve its products. Fine for test questions, not for real users' questions.

## 2026-12-18 · Step 8, finished: Gemini against Gemma

- **Model:** Gemini 3.8 Flash was overloaded (503) all morning on the free tier. 3.6 Flash answered, so all 10 questions ran on 3.6, to keep one model across the set. The 2 earlier 3.8 answers are not counted. Same price on the paid tier.
- **Result, read against the source text with the same four questions:** 9 correct (2 of them correct abstentions where retrieval missed), 1 partly, 0 wrong. Gemma: 2 correct, 6 partly, 2 wrong. When retrieval found the paragraph: 7 of 8 fully right, against 1 of 8.
- **Errors left:** an answer that names the main rule but not its exceptions, one that leaves out an alternative condition, and one Swedish word in a Danish answer.
- **What the automatic checks said:** 8/8 cite a correct paragraph, 0 invented, for both models. They could not tell a weak model from a strong one; reading could.
- **Lesson:** With the same retrieval and prompt, the model decided most of the answer quality. Retrieval is now the weaker link: both misses are retrieval misses.
- **Trace, first real figures (10 questions):** median 16.6 s per answer; the slowest waited 205 s on retries of an overloaded API. 6,553 of 7,466 output tokens were hidden thinking. $0.041 in total at list price, about 4 cents for 10 answers.
- **Caveat:** 10 questions and one reviewer. Enough to see a large difference, not a small one.

## 2026-12-18 · Step 11: API with safeguards, not hosted

- **Human stepped in:** The agent proposed hosting a public version. The human asked why, given the goal: to show what an AI engineer does, not to run a product. Agreed: show that it is ready to run and how it is protected, without hosting.
- **Looked outside first** (search summaries on "denial of wallet", OWASP LLM10 unbounded consumption). Taken: a request limit does not bound the bill, so a dollar budget is needed on top; limit input and output size; never leave the endpoint itself open. Rejected for now: Redis and an API gateway, more than one process needs.
- **Built:** FastAPI endpoint with a token, length limits, per-client rate limit, a daily dollar budget read from the trace table and checked against the worst-case cost before each call, refusal of models without a known price, and errors that return a trace id instead of details. Dockerfile (CPU PyTorch, non-root, read-only file system, model mounted read-only) and an opt-in compose service on loopback only.
- **Tested:** 12 API tests with a fake model. Four safeguards were removed on purpose (budget, token, rate limit, error details), and each time a test failed. Run for real locally: missing and wrong token gave 401, a real question gave a correct answer (Lejeloven § 59, at most 3 months' rent) in 71 s at $0.003.
- **Not done:** the Docker image has not been built (about 1 GB to download).

## 2026-12-22 · MCP server for agents

- **Goal:** A separate project, an agent that drafts decisions on requests for access to documents, needs to look up the law.
- **Agent:** `POST /ask` did not fit: it returns a finished answer from a model, and the agent must judge and cite the law text itself. Proposed two tools over MCP instead of a new endpoint. **Human:** agreed.
- **Built:** `search_law` and `get_paragraph`. Its own token, not the API's, because the API can spend money.
- **Verified:** 27 new tests, 60 in total. Eleven protections and rules removed one at a time: ten turned a test red. The eleventh changed nothing, because that part of the pattern for reading "§ 15 b" was never needed. It was removed. Also run over real HTTP with the real embedding model, and with a forced internal error: the client is told that the tool failed, not why.
- **Measured before relying on it:** 14 questions, written first. Vector search in all laws found the right paragraph in the top 5 for 64%, and for 86% when it searched only the right law. The tool description now asks the agent to name the law.
- **Left as it is:** the two misses. Rewriting the questions until they hit would only have made the number look better. The gap is real: people say "CPR-nummer", and the law says "private forhold". The agent has to handle that, and its own evals will show whether it does.
- **Not done:** a container for the MCP server. It comes when the three projects are put together.

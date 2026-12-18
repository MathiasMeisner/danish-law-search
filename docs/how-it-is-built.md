# Where the answer comes from

danish-law-search answers questions about Danish law in everyday language: "When must I tell my boss I am pregnant?" The answer has to come from the law, not from what a language model remembers or guesses. So the model is the last step, and the smallest one. It gets five paragraphs and is told to answer from those only, with a citation after each claim. Everything before and after that step is ordinary engineering, and that is where most of the work went.

## The path of a question

1. **Search.** The question is turned into a vector by a local embedding model (Qwen3-Embedding-0.6B) and compared with the 526 paragraphs of seven laws, stored in PostgreSQL with pgvector. The five closest paragraphs are kept.
2. **Answer.** The paragraphs are numbered and sent to the model (Gemini, through its API) with the question. The instructions are short: answer in at most four sentences, put the source number after each claim, never cite a number you were not given, and if the answer is not in the sources, say exactly one fixed sentence and nothing else.
3. **Check.** The answer is parsed for citations. A number that points to no source is flagged as invented. The fixed sentence marks an abstention.
4. **Trace.** Everything about the call is stored: the sources and their similarity, time for search and model, retries and why, tokens, cost.

A paragraph (§) is the unit throughout. It is what the law itself cites, so an answer can point to "Lejeloven § 59" and a reader can look it up.

## One database

Everything lives in Postgres: the laws, the vectors, keyword search, the trace and the budget. At this size a separate vector database or search engine would add moving parts and no capability.

Keyword search is BM25, the ranking used by Elasticsearch and Lucene, written in SQL. Postgres' built-in `ts_rank` is not BM25: it has no term rarity and no length normalisation. To show the SQL version really is BM25, a test compares its top ten scores with an independent implementation on the same tokens, and the test was seen failing when the formula was broken on purpose.

The search method in use was chosen by measurement, not by reputation. On a fixed set of everyday questions, semantic search beat keyword search clearly, and standard hybrid search, the usual recommendation, did worse than semantic search alone. The reason is in the other write-up. Keyword search stays in the code as the baseline.

## Keeping the laws current

Laws change. The ingestion job fetches each law from Retsinformation, compares every paragraph with what is stored, and changes only what differs. A changed paragraph has its old vector deleted in the same transaction, so search can never match new text against an old meaning, even if the job stops before the new vector is made.

The job can run on a schedule. Each law is written together with its checkpoint, so a stopped run continues where it stopped, and a law that fails does not stop the others. Two guards protect the data: a law that would lose more than a fifth of its paragraphs is not applied, since that looks like a broken download rather than a new law, and more than 50 new vectors needs a deliberate start, because embedding is slow on a CPU. A run against the live source changed nothing and finished in nine seconds.

## An API is not a function call

A local function either works or throws. The model's API did more than that during this project: it was overloaded for hours, did not answer at all, and refused because the day's free quota was spent. The first two evaluation runs lost their answers because results were only written at the end.

Now overload and timeouts are retried with growing pauses, a spent daily quota stops at once because retrying cannot help, and each answer is saved as it arrives so a rerun continues. A cut-off answer is an error, not something to grade. All of it shows up in the trace, which is how the one answer that waited 205 seconds was found.

## Safeguards before anyone else calls it

The HTTP endpoint (`POST /ask`) is not hosted, but it is built as if it would be. The risk with an LLM endpoint is less that it breaks and more that it gets expensive. A limit on requests alone does not prevent that, since a few large requests can cost more than many small ones. So the limits are layered:

- **A token is required.** Without one configured, the server refuses to start.
- **Every call has a known worst case.** The question is limited to 500 characters and the answer to 4,096 tokens, hidden reasoning included.
- **Each client has a rate limit**, per minute and per day.
- **All clients share a daily budget in dollars.** Before the model is called, today's spending is read from the trace and the worst case of this call is added. If that exceeds the budget, the model is not called.
- **A model without a known price is refused** at start. Its cost could not be checked against anything.
- **Errors return a trace id**, never the provider's message or internal details.

Each safeguard has a test, and each test was seen failing with its safeguard removed.

Prices are stored with the date they apply from, since the current model's price doubles on 1 January. The trace can leave out the text of questions and answers, because users write personal things. On the free tier, the provider may use what is sent to improve its products: fine for test questions, not for real users.

## What it does not solve

The model can only be as right as what search hands it. When search misses the paragraph, the best outcome is an honest "I cannot answer", and in the evaluations that is what the current model did. Checking that an answer says what its source says is also not the same as checking that it is legally correct. That needs a lawyer.

The design choice underneath is simple: let the model do the part it is good at, turning sources into a plain answer, and keep the rest, what it sees, what it costs and what is recorded, in code that can be tested without a model.

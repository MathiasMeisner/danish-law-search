# A check that could not tell a weak model from a strong one

It is easy to build checks for a question-answering system that look rigorous: does the answer cite the right source, does it invent sources, does it abstain when it should. In this project those checks gave a weak model and a strong model the same score. Reading the answers showed one was mostly wrong and the other mostly right. This is what measuring found, and what it did not.

## Measure search first, separately

An answer can only be as good as the paragraphs it is given, so search was measured on its own before any model wrote anything. The question set is fixed: 61 questions in everyday Danish, each with the paragraph or paragraphs that answer it, checked against the law's text. A fixed set means methods are compared on equal terms, and a change can be measured instead of judged by feel.

It paid off twice.

**Keyword search split in two.** When a question used the law's own words, BM25 had the right paragraph in its top five every time. When it did not, it mostly failed: people say "sige op", the law says "opsigelse". That told us the problem was vocabulary, which semantic search addresses, not ranking, which a better formula would not fix.

**The standard advice made things worse.** Hybrid search, combining keyword and semantic results, is the usual recommendation, and outside practitioners warned it does not always help. Here it did worse than semantic search alone. On most questions the keyword list was noise, and the usual fusion method weighs both lists equally, so the noise pushed good results down. One question was recomputed by hand to confirm it. Without the measurement, hybrid search would have gone in because it is what everyone does. It was not tuned to fix the gap, since tuning on the same questions you report on only fits the method to the test.

## Then measure the answers, on two levels

For answers there are two separate questions. Did search hand the model a correct paragraph? And did the answer cite it? The first answer model was a small local one, Gemma 3 4B. On ten fixed questions, search found the right paragraph in eight. In all eight, the answer cited it. No answer invented a source.

Eight out of eight looked good. It was not.

## Reading the answers

Whether an answer is legally correct needs a lawyer. Whether it says what its source says does not. So each answer was read against the paragraph text with four questions:

1. Is each claim in the source it cites?
2. Does it answer the question that was asked?
3. Is anything unrelated added?
4. Is an "if" turned into a certainty?

Read that way, one of the eight was fully right. The errors were the kind a citation check cannot see: an unrelated source mixed in, a claim pinned to the wrong source, a condition in the law ("she is disqualified *if* her husband has an interest in the case") turned into a flat "no", the one sentence that answered the question left out. One answer said it could not answer and then answered anyway.

The citation check was not useless. It would catch a model inventing sources, which is a real failure. But it measured that the model pointed at the right paragraph, not that it read it correctly.

## Same search, different model

The next step changed one thing: the model. The search, the five paragraphs and the instructions stayed the same, and the answers went to Gemini, a large model behind an API, the way most companies build this.

The automatic checks gave the same result as before: eight of eight cite a correct paragraph, nothing invented. Read against the sources, seven of the eight were fully right, and the eighth named the main rule but not its exceptions. Where search had missed, it said it could not answer, both times.

So the checks that had looked rigorous could not tell the two models apart. Reading could.

## What else measuring turned up

- **Temperature 0 was not repeatable.** With the local model, six of ten answers changed wording between two identical runs. One run of an answer evaluation is a sample, not a fixed result.
- **The weak link moved.** With the stronger model, both questions it could not answer were search misses. The next improvement is in search, not in the prompt.
- **The cost is mostly thinking.** The trace showed that nearly nine in ten output tokens were the model's hidden reasoning, billed as output. The law text sent in was the cheap part. Ten answers cost about four cents at list price.

## What this does and does not show

Ten questions and one reader are enough to see a large difference like this one, not a small one, and that was the point: the measurements were sized to answer a question, not to produce a leaderboard. The four reading questions are a faithfulness check, not legal review.

The lesson is about checks in general. An automatic check that is easy to compute tends to measure something next to the thing you care about. It is worth building, because it catches its own kind of failure cheaply and on every run. It is not worth trusting until someone has read enough of the output to know what it misses.

-- One row per question asked: what was found, what the model did, how long it took, what it cost.
-- Failed calls are stored too. They are the ones you need to look up later.
CREATE TABLE IF NOT EXISTS trace (
  id              bigserial PRIMARY KEY,
  at              timestamptz NOT NULL DEFAULT now(),
  purpose         text NOT NULL,          -- 'ask', 'eval' or 'api'
  question        text,                   -- NULL when content is not stored (TRACE_CONTENT=0)
  answer          text,
  status          text NOT NULL CHECK (status IN ('ok', 'failed')),
  error           text,
  -- Retrieval
  method          text NOT NULL,
  embed_model     text NOT NULL,
  sources         jsonb,                  -- [{"citation": ..., "score": ...}], best first
  retrieval_ms    int,
  -- Model call
  llm             text NOT NULL,
  prompt_version  text NOT NULL,          -- changes when the instructions change
  llm_ms          int,                    -- the call that succeeded
  wait_ms         int,                    -- failed attempts and the pauses between them
  retries         text[] NOT NULL DEFAULT '{}',  -- why each failed attempt failed, e.g. {503,timeout}
  input_tokens    int,
  output_tokens   int,                    -- the visible answer
  thinking_tokens int,                    -- hidden reasoning, billed as output
  cost_usd        numeric(12, 8),         -- at the paid list price, also on the free tier. NULL = price unknown
  -- Automatic checks
  abstained       boolean,
  cited           text[],
  invented        int[]
);

CREATE INDEX IF NOT EXISTS trace_at_idx ON trace (at);

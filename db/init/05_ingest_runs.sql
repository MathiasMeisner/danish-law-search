-- A law keeps its row, and its chunks their ids, when a new version replaces the old one.
-- So a law is identified by name, not by the accession number of one version.
CREATE UNIQUE INDEX IF NOT EXISTS law_name_idx ON law (name);

-- History of the ingestion job, and its checkpoint: an unfinished run is continued, not restarted.
CREATE TABLE IF NOT EXISTS ingest_run (
  id          serial PRIMARY KEY,
  started_at  timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  status      text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'done', 'failed', 'abandoned')),
  embedded    int NOT NULL DEFAULT 0,
  error       text
);

-- One row per law per run. Written in the same transaction as the law's changes,
-- so a law is never marked done without its data, or the other way round.
CREATE TABLE IF NOT EXISTS ingest_step (
  run_id    int  NOT NULL REFERENCES ingest_run(id) ON DELETE CASCADE,
  law       text NOT NULL,
  status    text NOT NULL CHECK (status IN ('done', 'failed')),
  added     int  NOT NULL DEFAULT 0,
  changed   int  NOT NULL DEFAULT 0,
  removed   int  NOT NULL DEFAULT 0,
  unchanged int  NOT NULL DEFAULT 0,
  error     text,
  at        timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (run_id, law)
);

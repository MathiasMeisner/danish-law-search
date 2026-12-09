-- One row per law version. Only versions with status 'Valid' are loaded.
CREATE TABLE law (
  id            serial PRIMARY KEY,
  accession     text NOT NULL UNIQUE,      -- Retsinformation's id for this exact version
  eli           text NOT NULL,             -- address, e.g. /eli/lta/2014/433
  name          text NOT NULL,             -- popular name used in citations
  title         text NOT NULL,
  status        text NOT NULL,
  valid_from    date,
  ministry      text,
  fetched_at    timestamptz NOT NULL DEFAULT now()
);

-- One row per paragraph (§): the unit we search and cite.
CREATE TABLE chunk (
  id          serial PRIMARY KEY,
  law_id      int NOT NULL REFERENCES law(id) ON DELETE CASCADE,
  paragraph   text NOT NULL,               -- internal id, e.g. 9a
  chapter     text,                        -- e.g. "Kapitel 4 · Partens aktindsigt"
  citation    text NOT NULL,               -- e.g. "Forvaltningsloven § 9 a"
  text        text NOT NULL,
  -- Keyword search: the text as a list of Danish word stems, kept up to date by Postgres.
  tsv         tsvector GENERATED ALWAYS AS (to_tsvector('danish', text)) STORED,
  UNIQUE (law_id, paragraph)
);

CREATE INDEX chunk_tsv_idx ON chunk USING gin (tsv);

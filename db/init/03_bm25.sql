-- BM25 (Okapi BM25, the variant used by Lucene and Elasticsearch), computed in Postgres.
--
-- Tokenizing is Postgres' Danish configuration: words are lower-cased, stop words dropped,
-- and each word cut to its stem (the `tsv` column on chunk). BM25 is the scoring on top:
--
--   score(chunk, query) = sum over query terms t of
--       idf(t) * tf / (tf + k1 * (1 - b + b * dl / avgdl))
--   idf(t) = ln(1 + (N - df + 0.5) / (df + 0.5))
--
--   tf     how often t occurs in the chunk         (more is better, but it flattens out: k1)
--   df     how many chunks contain t               (rare terms weigh more: idf)
--   dl     number of terms in the chunk            (long chunks are discounted: b)
--   avgdl  average dl;  N  number of chunks
--
-- Textbook BM25 multiplies by (k1 + 1). Lucene dropped that factor in version 8: it scales every
-- score by the same number, so the ranking is identical. We follow Lucene exactly.
--
-- The statistics are materialized views. Refresh them after loading (ingest does it).

-- How often each term occurs in each chunk.
-- Limit: a tsvector keeps at most 256 positions per term, so tf is capped at 256. Our longest
-- paragraph has about 1,000 words, so no real term comes close.
CREATE MATERIALIZED VIEW chunk_term AS
SELECT c.id AS chunk_id, t.lexeme AS term, array_length(t.positions, 1) AS tf
FROM chunk c, unnest(c.tsv) AS t;

CREATE INDEX chunk_term_term_idx ON chunk_term (term);

-- Length of each chunk in terms (0 for a chunk with no terms, so N and avgdl count every chunk).
CREATE MATERIALIZED VIEW chunk_len AS
SELECT c.id AS chunk_id, coalesce(sum(ct.tf), 0)::float8 AS dl
FROM chunk c LEFT JOIN chunk_term ct ON ct.chunk_id = c.id
GROUP BY c.id;

CREATE UNIQUE INDEX chunk_len_chunk_idx ON chunk_len (chunk_id);

-- In how many chunks each term occurs.
CREATE MATERIALIZED VIEW term_df AS
SELECT term, count(*)::float8 AS df
FROM chunk_term
GROUP BY term;

CREATE UNIQUE INDEX term_df_term_idx ON term_df (term);

-- Top k chunks for a query. Query words go through the same Danish tokenizing as the chunks.
-- Each distinct query term counts once.
CREATE FUNCTION bm25_search(query text, k int DEFAULT 10, k1 float8 DEFAULT 1.2, b float8 DEFAULT 0.75)
RETURNS TABLE (chunk_id int, score float8)
LANGUAGE sql STABLE AS $$
  WITH q AS (
    SELECT DISTINCT t.lexeme AS term FROM unnest(to_tsvector('danish', query)) AS t
  ), stats AS (
    SELECT count(*)::float8 AS n, avg(dl) AS avgdl FROM chunk_len
  )
  SELECT ct.chunk_id,
         sum(
           ln(1 + (s.n - d.df + 0.5) / (d.df + 0.5))
           * ct.tf
           / (ct.tf + k1 * (1 - b + b * l.dl / s.avgdl))
         ) AS score
  FROM q
  JOIN chunk_term ct ON ct.term = q.term
  JOIN term_df d ON d.term = q.term
  JOIN chunk_len l ON l.chunk_id = ct.chunk_id
  CROSS JOIN stats s
  GROUP BY ct.chunk_id
  ORDER BY score DESC, ct.chunk_id
  LIMIT k
$$;

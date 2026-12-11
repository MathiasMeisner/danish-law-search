-- One embedding per chunk per model, so models can be compared side by side.
-- The vector has no fixed size because models differ. Without a size there is no index,
-- which is fine at 526 chunks: an exact scan over all of them takes milliseconds.
-- Rows disappear with their chunk (ingest replaces chunks), so embed again after ingest.
CREATE TABLE IF NOT EXISTS chunk_embedding (
    chunk_id  int    NOT NULL REFERENCES chunk(id) ON DELETE CASCADE,
    model     text   NOT NULL,
    embedding vector NOT NULL,
    PRIMARY KEY (chunk_id, model)
);

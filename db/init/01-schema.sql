-- Runs automatically on first container startup (docker-entrypoint-initdb.d).
-- Safe to re-apply manually: everything is IF NOT EXISTS.

CREATE EXTENSION IF NOT EXISTS vector;

-- Parent chunks: large, semantically coherent sections fed to the LLM.
-- NOT embedded.
CREATE TABLE IF NOT EXISTS parents (
    id         TEXT PRIMARY KEY,          -- stable uuid5 derived from document|section|seq
    text       TEXT NOT NULL,
    document   TEXT NOT NULL,             -- source file, relative path
    section    TEXT NOT NULL DEFAULT '',  -- markdown header path, e.g. "Benefits > PTO > Holidays"
    n_chars    INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Child chunks: small, embedded, used for precise vector search.
CREATE TABLE IF NOT EXISTS children (
    id        BIGSERIAL PRIMARY KEY,
    chunk_id  TEXT NOT NULL UNIQUE,       -- stable uuid5 derived from parent id + child seq
    parent_id TEXT NOT NULL REFERENCES parents(id) ON DELETE CASCADE,
    text      TEXT NOT NULL,
    embedding vector(1536),               -- text-embedding-3-small
    document  TEXT NOT NULL,
    section   TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS children_parent_id_idx ON children (parent_id);

-- HNSW index for cosine distance (<=> operator).
CREATE INDEX IF NOT EXISTS children_embedding_hnsw
    ON children USING hnsw (embedding vector_cosine_ops);

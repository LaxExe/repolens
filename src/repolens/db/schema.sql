-- RepoLens database schema. Safe to run repeatedly (everything is IF NOT EXISTS).
-- {EMBEDDING_DIM} is replaced by db.connection.init_db() with the configured dimension.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS repos (
    id              BIGSERIAL PRIMARY KEY,
    owner           TEXT NOT NULL,
    name            TEXT NOT NULL,
    commit_sha      TEXT NOT NULL,
    default_branch  TEXT,
    description     TEXT,
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','indexing','ready','failed')),
    error           TEXT,
    chunkers        TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    file_count      INT,
    chunk_count     INT,
    total_bytes     BIGINT,
    repo_map        TEXT,
    embed_tokens    BIGINT DEFAULT 0,
    index_cost_usd  NUMERIC(10,4) DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    indexed_at      TIMESTAMPTZ,
    UNIQUE (owner, name, commit_sha)
);

CREATE TABLE IF NOT EXISTS files (
    id          BIGSERIAL PRIMARY KEY,
    repo_id     BIGINT NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
    path        TEXT NOT NULL,
    language    TEXT,
    size_bytes  INT NOT NULL,
    line_count  INT NOT NULL,
    content     TEXT NOT NULL,
    UNIQUE (repo_id, path)
);

CREATE TABLE IF NOT EXISTS chunks (
    id             BIGSERIAL PRIMARY KEY,
    repo_id        BIGINT NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
    file_id        BIGINT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    chunker        TEXT NOT NULL CHECK (chunker IN ('ast','fixed')),
    path           TEXT NOT NULL,
    language       TEXT,
    kind           TEXT NOT NULL,
    symbol_name    TEXT,
    parent_symbol  TEXT,
    signature      TEXT,
    start_line     INT NOT NULL,
    end_line       INT NOT NULL,
    content        TEXT NOT NULL,
    embed_text     TEXT NOT NULL,
    search_tsv     TSVECTOR NOT NULL,
    embedding      VECTOR({EMBEDDING_DIM}) NOT NULL,
    token_estimate INT NOT NULL
);

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_tsv_gin        ON chunks USING gin (search_tsv);
CREATE INDEX IF NOT EXISTS chunks_repo_chunker   ON chunks (repo_id, chunker);
CREATE INDEX IF NOT EXISTS chunks_repo_symbol    ON chunks (repo_id, lower(symbol_name));

CREATE TABLE IF NOT EXISTS index_jobs (
    id           BIGSERIAL PRIMARY KEY,
    repo_id      BIGINT NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
    chunkers     TEXT[] NOT NULL DEFAULT ARRAY['ast'],
    status       TEXT NOT NULL DEFAULT 'queued'
                 CHECK (status IN ('queued','running','done','failed')),
    attempts     INT NOT NULL DEFAULT 0,
    progress     JSONB NOT NULL DEFAULT '{}'::jsonb,
    error        TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at   TIMESTAMPTZ,
    finished_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS index_jobs_status ON index_jobs (status, id);

CREATE TABLE IF NOT EXISTS query_logs (
    id                  BIGSERIAL PRIMARY KEY,
    repo_id             BIGINT REFERENCES repos(id) ON DELETE SET NULL,
    mode                TEXT NOT NULL,
    strategy            TEXT,
    model               TEXT,
    question            TEXT NOT NULL,
    answer              TEXT,
    citations           JSONB,
    retrieved           JSONB,
    tool_calls          JSONB,
    input_tokens        INT DEFAULT 0,
    output_tokens       INT DEFAULT 0,
    cache_read_tokens   INT DEFAULT 0,
    cache_write_tokens  INT DEFAULT 0,
    embed_tokens        INT DEFAULT 0,
    rerank_tokens       INT DEFAULT 0,
    cost_usd            NUMERIC(10,5) DEFAULT 0,
    stage_ms            JSONB,
    total_ms            INT,
    status              TEXT NOT NULL DEFAULT 'ok',
    error               TEXT,
    client_ip_hash      TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS query_logs_created ON query_logs (created_at);

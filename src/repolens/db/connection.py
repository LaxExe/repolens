"""Database connections.

A single connection pool is shared by the whole process. Every connection handed out has
pgvector's types registered, so Python lists/numpy arrays can be passed as vectors.

Usage:
    with connection() as conn:          # commits on success, rolls back on error
        queries.get_repo(conn, 1)
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool

from repolens.config import get_settings

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

_pool: ConnectionPool | None = None


def _configure(conn: psycopg.Connection) -> None:
    # Why: pgvector must be registered per connection so vectors round-trip as numpy arrays.
    register_vector(conn)


def get_pool() -> ConnectionPool:
    """Create the pool on first use (lazily, so importing this module never touches the DB)."""
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            get_settings().database_url,
            min_size=1,
            max_size=10,
            configure=_configure,
            open=True,
        )
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def connection() -> Iterator[psycopg.Connection]:
    """Borrow a connection; the transaction commits when the block exits without error."""
    with get_pool().connection() as conn:
        yield conn


def schema_sql(embedding_dim: int | None = None) -> str:
    dim = embedding_dim or get_settings().embedding_dim
    return SCHEMA_PATH.read_text().replace("{EMBEDDING_DIM}", str(int(dim)))


TABLES = "query_logs, index_jobs, chunks, files, repos"


class SchemaMismatch(RuntimeError):
    """The stored vectors have a different size than EMBEDDING_DIM."""


def init_db(database_url: str | None = None, reset: bool = False) -> None:
    """Create the extension, tables and indexes. Idempotent.

    `reset=True` drops every RepoLens table first (all indexed data is lost). That is needed
    after changing EMBEDDING_DIM, because the vector column's size is fixed when the table
    is created. Without it, a size mismatch is reported instead of failing later.

    Uses its own plain connection because the pool's per-connection setup needs the
    `vector` extension to already exist.
    """
    url = database_url or get_settings().database_url
    with psycopg.connect(url, autocommit=True) as conn:
        if reset:
            conn.execute(f"DROP TABLE IF EXISTS {TABLES} CASCADE")  # type: ignore[arg-type]
        conn.execute(schema_sql())  # type: ignore[arg-type]
        row = conn.execute(
            "SELECT atttypmod FROM pg_attribute "
            "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"
        ).fetchone()
    want = get_settings().embedding_dim
    if row and row[0] > 0 and row[0] != want:
        raise SchemaMismatch(
            f"The database stores {row[0]}-dimension vectors but EMBEDDING_DIM is {want}. "
            "Run `repolens db init --reset` to recreate the tables (indexed repos are "
            "deleted and must be indexed again)."
        )

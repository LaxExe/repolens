"""Semantic search: find chunks whose embeddings are closest to the question's embedding.

This catches meaning rather than exact words: "check the password" can match
`def verify_credentials(...)` even though no word is shared.
"""

from __future__ import annotations

from collections.abc import Sequence

import psycopg

from repolens.db import queries


def vector_search(
    conn: psycopg.Connection,
    repo_id: int,
    chunker: str,
    query_vector: Sequence[float],
    limit: int,
) -> list[int]:
    """Chunk ids ordered from most to least similar (cosine distance via pgvector)."""
    return [
        chunk_id
        for chunk_id, _ in queries.vector_search(conn, repo_id, chunker, query_vector, limit)
    ]

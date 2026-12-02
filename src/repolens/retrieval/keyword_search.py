"""Keyword search: Postgres full-text search over identifier-expanded chunk text.

This is exact where embeddings are fuzzy: a question naming `SESSION_COOKIE_NAME` finds the
chunks that contain it. Terms are OR-ed and ranked with ts_rank_cd, so chunks matching more
(and higher-weighted) terms come first.
"""

from __future__ import annotations

import psycopg

from repolens.db import queries
from repolens.retrieval.tokenize import question_terms, to_tsquery


def keyword_search(
    conn: psycopg.Connection, repo_id: int, chunker: str, question: str, limit: int
) -> list[int]:
    """Chunk ids ordered by text-search rank. Empty if the question has no usable terms."""
    terms = question_terms(question)
    if not terms:
        return []
    return [
        cid for cid, _ in queries.keyword_search(conn, repo_id, chunker, to_tsquery(terms), limit)
    ]

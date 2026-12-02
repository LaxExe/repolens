"""Database layer: schema is idempotent and basic reads/writes round-trip."""

from __future__ import annotations

import pytest

from repolens.db import queries
from repolens.db.connection import connection, init_db
from repolens.models import Chunk, FileRecord

pytestmark = pytest.mark.integration


def _chunk(path: str, start: int, end: int, name: str) -> Chunk:
    return Chunk(
        path=path,
        language="python",
        kind="function",
        symbol_name=name,
        parent_symbol=None,
        signature=f"def {name}():",
        start_line=start,
        end_line=end,
        content=f"def {name}():\n    pass",
        embed_text=f"# symbol: {name}\ndef {name}():\n    pass",
        chunker="ast",
    )


def test_schema_is_idempotent(db: str) -> None:
    init_db(db)
    init_db(db)


def test_repo_file_chunk_roundtrip(db: str) -> None:
    files = [FileRecord("app/auth.py", "python", 40, 2, "def login():\n    pass\n")]
    chunks = [_chunk("app/auth.py", 1, 2, "login")]
    with connection() as conn:
        repo = queries.create_or_get_repo(conn, "acme", "widgets", "a" * 40, "main", "desc")
        again = queries.create_or_get_repo(conn, "acme", "widgets", "a" * 40)
        assert again.id == repo.id
        queries.replace_repo_content(
            conn, repo.id, files, chunks, [[0.1] * 64], [("login", "def login pass")], [10]
        )
        queries.mark_repo_ready(
            conn,
            repo.id,
            chunkers=["ast"],
            file_count=1,
            chunk_count=1,
            total_bytes=40,
            repo_map="map",
            embed_tokens=10,
            index_cost_usd=0.0,
        )

    with connection() as conn:
        loaded = queries.get_repo(conn, repo.id)
        assert loaded is not None and loaded.status == "ready" and loaded.chunkers == ["ast"]
        f = queries.get_file(conn, repo.id, "app/auth.py")
        assert f is not None and f.line_count == 2
        hits = queries.keyword_search(conn, repo.id, "ast", "login", 5)
        assert len(hits) == 1
        vec_hits = queries.vector_search(conn, repo.id, "ast", [0.1] * 64, 5)
        assert vec_hits[0][1] == pytest.approx(0.0, abs=1e-5)
        by_id = queries.get_chunks_by_ids(conn, [hits[0][0]])
        assert by_id[hits[0][0]].symbol_name == "login"
        syms = queries.find_symbols(conn, repo.id, "LOG")
        assert syms and syms[0]["symbol_name"] == "login"


def test_job_queue_claims_once(db: str) -> None:
    with connection() as conn:
        repo = queries.create_or_get_repo(conn, "acme", "widgets", "b" * 40)
        job_id = queries.enqueue_index_job(conn, repo.id, ["ast"])
        assert queries.enqueue_index_job(conn, repo.id, ["ast"]) == job_id  # no duplicates
    with connection() as conn:
        job = queries.claim_next_job(conn)
        assert job is not None and job.id == job_id and job.attempts == 1
    with connection() as conn:
        assert queries.claim_next_job(conn) is None
        queries.finish_job(conn, job_id, "done")
        latest = queries.get_latest_job(conn, repo.id)
        assert latest is not None and latest.status == "done"


def test_vector_search_filters_by_repo(db: str) -> None:
    """With several repos in the table, a filtered HNSW search still returns k rows."""
    with connection() as conn:
        for i in range(3):
            repo = queries.create_or_get_repo(conn, "acme", f"r{i}", str(i) * 40)
            n = 30
            files = [FileRecord(f"f{j}.py", "python", 10, 1, "x") for j in range(n)]
            chunks = [_chunk(f"f{j}.py", 1, 1, f"fn{j}") for j in range(n)]
            vecs = [[float((i * n + j) % 7 + 1)] + [0.5] * 63 for j in range(n)]
            queries.replace_repo_content(
                conn, repo.id, files, chunks, vecs, [("a", "b")] * n, [1] * n
            )
        last_repo_id = repo.id
    with connection() as conn:
        hits = queries.vector_search(conn, last_repo_id, "ast", [1.0] + [0.5] * 63, 10)
    assert len(hits) == 10

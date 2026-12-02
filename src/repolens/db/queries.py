"""Every SQL statement in RepoLens, each wrapped in a typed function.

Why keep all SQL here: it is easy to review, test and optimise in one place, and the rest
of the code works with Python objects instead of query strings. Every function takes an
open connection, so callers control transactions (see `db.connection.connection()`).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np
import psycopg
from psycopg.rows import dict_row

from repolens.models import Chunk, FileRecord, RetrievedChunk

# ---------------------------------------------------------------------------
# Row types
# ---------------------------------------------------------------------------


@dataclass
class RepoRow:
    id: int
    owner: str
    name: str
    commit_sha: str
    default_branch: str | None
    description: str | None
    status: str
    error: str | None
    chunkers: list[str]
    file_count: int | None
    chunk_count: int | None
    total_bytes: int | None
    repo_map: str | None
    embed_tokens: int | None
    index_cost_usd: float | None
    created_at: datetime
    indexed_at: datetime | None

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def short_sha(self) -> str:
        return self.commit_sha[:7]


@dataclass
class JobRow:
    id: int
    repo_id: int
    chunkers: list[str]
    status: str
    attempts: int
    progress: dict[str, Any]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


@dataclass
class FileRow:
    path: str
    language: str | None
    line_count: int
    content: str


def _repo(row: dict[str, Any] | None) -> RepoRow | None:
    if row is None:
        return None
    row = dict(row)
    if row.get("index_cost_usd") is not None:
        row["index_cost_usd"] = float(row["index_cost_usd"])
    return RepoRow(**row)


_REPO_COLS = """id, owner, name, commit_sha, default_branch, description, status, error, chunkers,
    file_count, chunk_count, total_bytes, repo_map, embed_tokens, index_cost_usd,
    created_at, indexed_at"""

# ---------------------------------------------------------------------------
# Repos
# ---------------------------------------------------------------------------


def get_repo(conn: psycopg.Connection, repo_id: int) -> RepoRow | None:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(f"SELECT {_REPO_COLS} FROM repos WHERE id = %s", (repo_id,))
        return _repo(cur.fetchone())


def get_repo_by_sha(conn: psycopg.Connection, owner: str, name: str, sha: str) -> RepoRow | None:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"SELECT {_REPO_COLS} FROM repos "
            "WHERE lower(owner) = lower(%s) AND lower(name) = lower(%s) AND commit_sha = %s",
            (owner, name, sha),
        )
        return _repo(cur.fetchone())


def find_latest_ready_repo(conn: psycopg.Connection, owner: str, name: str) -> RepoRow | None:
    """The most recently indexed ready version of owner/name (used by the CLI's `<owner/name>`)."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"SELECT {_REPO_COLS} FROM repos "
            "WHERE lower(owner) = lower(%s) AND lower(name) = lower(%s) AND status = 'ready' "
            "ORDER BY indexed_at DESC NULLS LAST LIMIT 1",
            (owner, name),
        )
        return _repo(cur.fetchone())


def create_or_get_repo(
    conn: psycopg.Connection,
    owner: str,
    name: str,
    sha: str,
    default_branch: str | None = None,
    description: str | None = None,
) -> RepoRow:
    """Insert the repo@sha row if missing; return the row either way."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            INSERT INTO repos (owner, name, commit_sha, default_branch, description)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (owner, name, commit_sha) DO UPDATE
                SET default_branch = COALESCE(EXCLUDED.default_branch, repos.default_branch),
                    description = COALESCE(EXCLUDED.description, repos.description)
            RETURNING """
            + _REPO_COLS,
            (owner, name, sha, default_branch, description),
        )
        row = _repo(cur.fetchone())
        assert row is not None
        return row


def update_repo_status(
    conn: psycopg.Connection, repo_id: int, status: str, error: str | None = None
) -> None:
    conn.execute("UPDATE repos SET status = %s, error = %s WHERE id = %s", (status, error, repo_id))


def list_repos(
    conn: psycopg.Connection, limit: int = 50, ready_only: bool = False
) -> list[RepoRow]:
    where = "WHERE status = 'ready'" if ready_only else ""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"SELECT {_REPO_COLS} FROM repos {where} "
            "ORDER BY COALESCE(indexed_at, created_at) DESC LIMIT %s",
            (limit,),
        )
        return [r for r in (_repo(x) for x in cur.fetchall()) if r is not None]


def replace_repo_content(
    conn: psycopg.Connection,
    repo_id: int,
    files: Sequence[FileRecord],
    chunks: Sequence[Chunk],
    embeddings: Sequence[Sequence[float]],
    search_texts: Sequence[tuple[str, str]],
    token_estimates: Sequence[int],
) -> None:
    """Delete and re-insert every file and chunk of a repo (call inside one transaction).

    `search_texts[i]` is (high-weight text, body text) for chunk i: path/symbol words get
    weight A, the body gets weight D, so a match in a function name ranks above a match
    buried in a comment.
    """
    if not (len(chunks) == len(embeddings) == len(search_texts) == len(token_estimates)):
        raise ValueError("chunks, embeddings, search_texts and token_estimates must align")

    conn.execute("DELETE FROM chunks WHERE repo_id = %s", (repo_id,))
    conn.execute("DELETE FROM files WHERE repo_id = %s", (repo_id,))

    file_ids: dict[str, int] = {}
    with conn.cursor() as cur:
        for f in files:
            cur.execute(
                "INSERT INTO files (repo_id, path, language, size_bytes, line_count, content) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (repo_id, f.path, f.language, f.size_bytes, f.line_count, f.content),
            )
            row = cur.fetchone()
            assert row is not None
            file_ids[f.path] = row[0]

        rows = [
            (
                repo_id,
                file_ids[c.path],
                c.chunker,
                c.path,
                c.language,
                c.kind,
                c.symbol_name,
                c.parent_symbol,
                c.signature,
                c.start_line,
                c.end_line,
                c.content,
                c.embed_text,
                st[0],
                st[1],
                np.asarray(emb, dtype=np.float32),
                tok,
            )
            for c, emb, st, tok in zip(
                chunks, embeddings, search_texts, token_estimates, strict=True
            )
        ]
        cur.executemany(
            """
            INSERT INTO chunks (repo_id, file_id, chunker, path, language, kind, symbol_name,
                parent_symbol, signature, start_line, end_line, content, embed_text,
                search_tsv, embedding, token_estimate)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                setweight(to_tsvector('simple', %s), 'A') ||
                setweight(to_tsvector('simple', %s), 'D'),
                %s, %s)
            """,
            rows,
        )


def mark_repo_ready(
    conn: psycopg.Connection,
    repo_id: int,
    *,
    chunkers: Sequence[str],
    file_count: int,
    chunk_count: int,
    total_bytes: int,
    repo_map: str,
    embed_tokens: int,
    index_cost_usd: float,
) -> None:
    conn.execute(
        """
        UPDATE repos SET status = 'ready', error = NULL, chunkers = %s, file_count = %s,
            chunk_count = %s, total_bytes = %s, repo_map = %s, embed_tokens = %s,
            index_cost_usd = %s, indexed_at = now()
        WHERE id = %s
        """,
        (
            list(chunkers),
            file_count,
            chunk_count,
            total_bytes,
            repo_map,
            embed_tokens,
            index_cost_usd,
            repo_id,
        ),
    )


# ---------------------------------------------------------------------------
# Index jobs (a tiny Postgres-backed queue)
# ---------------------------------------------------------------------------

_JOB_COLS = """id, repo_id, chunkers, status, attempts, progress, error, created_at,
    started_at, finished_at"""


def enqueue_index_job(conn: psycopg.Connection, repo_id: int, chunkers: Sequence[str]) -> int:
    """Queue a job unless one is already queued or running for this repo."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM index_jobs WHERE repo_id = %s AND status IN ('queued','running') "
            "ORDER BY id DESC LIMIT 1",
            (repo_id,),
        )
        existing = cur.fetchone()
        if existing:
            return int(existing[0])
        cur.execute(
            "INSERT INTO index_jobs (repo_id, chunkers) VALUES (%s, %s) RETURNING id",
            (repo_id, list(chunkers)),
        )
        row = cur.fetchone()
        assert row is not None
        return int(row[0])


def claim_next_job(conn: psycopg.Connection) -> JobRow | None:
    """Atomically take the oldest queued job.

    Why `FOR UPDATE SKIP LOCKED`: several workers can poll at once; each locks a different
    row and none of them blocks waiting on another.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""
            UPDATE index_jobs SET status = 'running', started_at = now(), attempts = attempts + 1
            WHERE id = (
                SELECT id FROM index_jobs WHERE status = 'queued'
                ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1
            )
            RETURNING {_JOB_COLS}
            """
        )
        row = cur.fetchone()
        return JobRow(**row) if row else None


def update_job_progress(conn: psycopg.Connection, job_id: int, progress: dict[str, Any]) -> None:
    conn.execute(
        "UPDATE index_jobs SET progress = %s WHERE id = %s", (json.dumps(progress), job_id)
    )


def finish_job(
    conn: psycopg.Connection, job_id: int, status: str, error: str | None = None
) -> None:
    conn.execute(
        "UPDATE index_jobs SET status = %s, error = %s, finished_at = now() WHERE id = %s",
        (status, error, job_id),
    )


def requeue_job(conn: psycopg.Connection, job_id: int, error: str) -> None:
    conn.execute(
        "UPDATE index_jobs SET status = 'queued', error = %s WHERE id = %s", (error, job_id)
    )


def get_latest_job(conn: psycopg.Connection, repo_id: int) -> JobRow | None:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"SELECT {_JOB_COLS} FROM index_jobs WHERE repo_id = %s ORDER BY id DESC LIMIT 1",
            (repo_id,),
        )
        row = cur.fetchone()
        return JobRow(**row) if row else None


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


def vector_search(
    conn: psycopg.Connection,
    repo_id: int,
    chunker: str,
    query_vector: Sequence[float],
    limit: int,
) -> list[tuple[int, float]]:
    """Nearest chunks by cosine distance, filtered to one repo and chunker.

    Why the SET LOCALs: HNSW is approximate and the repo filter is applied to its output.
    Iterative scans (pgvector >= 0.8) keep scanning until `limit` rows pass the filter.
    """
    ef = max(40, int(limit))
    conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
    conn.execute(f"SET LOCAL hnsw.ef_search = {ef}")
    rows = conn.execute(
        """
        SELECT id, embedding <=> %s AS distance FROM chunks
        WHERE repo_id = %s AND chunker = %s
        ORDER BY embedding <=> %s LIMIT %s
        """,
        (
            np.asarray(query_vector, dtype=np.float32),
            repo_id,
            chunker,
            np.asarray(query_vector, dtype=np.float32),
            limit,
        ),
    ).fetchall()
    # relaxed_order can return rows slightly out of order; re-sort exactly.
    return sorted(((int(r[0]), float(r[1])) for r in rows), key=lambda x: x[1])


def keyword_search(
    conn: psycopg.Connection, repo_id: int, chunker: str, tsquery: str, limit: int
) -> list[tuple[int, float]]:
    """Full-text search ranked by ts_rank_cd (normalisation 32 = rank / (rank + 1))."""
    if not tsquery:
        return []
    rows = conn.execute(
        """
        SELECT id, ts_rank_cd(search_tsv, q, 32) AS rank
        FROM chunks, to_tsquery('simple', %s) AS q
        WHERE repo_id = %s AND chunker = %s AND search_tsv @@ q
        ORDER BY rank DESC, id LIMIT %s
        """,
        (tsquery, repo_id, chunker, limit),
    ).fetchall()
    return [(int(r[0]), float(r[1])) for r in rows]


def get_chunks_by_ids(conn: psycopg.Connection, ids: Sequence[int]) -> dict[int, RetrievedChunk]:
    if not ids:
        return {}
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT id, path, start_line, end_line, symbol_name, parent_symbol, kind, content,
                embed_text
            FROM chunks WHERE id = ANY(%s)
            """,
            (list(ids),),
        )
        return {
            r["id"]: RetrievedChunk(
                chunk_id=r["id"],
                path=r["path"],
                start_line=r["start_line"],
                end_line=r["end_line"],
                symbol_name=r["symbol_name"],
                parent_symbol=r["parent_symbol"],
                kind=r["kind"],
                content=r["content"],
                embed_text=r["embed_text"],
            )
            for r in cur.fetchall()
        }


# ---------------------------------------------------------------------------
# Files and symbols (used by agent tools and citation validation)
# ---------------------------------------------------------------------------


def get_file(conn: psycopg.Connection, repo_id: int, path: str) -> FileRow | None:
    row = conn.execute(
        "SELECT path, language, line_count, content FROM files WHERE repo_id = %s AND path = %s",
        (repo_id, path),
    ).fetchone()
    return FileRow(*row) if row else None


def list_files(conn: psycopg.Connection, repo_id: int) -> list[tuple[str, int]]:
    rows = conn.execute(
        "SELECT path, line_count FROM files WHERE repo_id = %s ORDER BY path", (repo_id,)
    ).fetchall()
    return [(r[0], int(r[1])) for r in rows]


def file_line_counts(conn: psycopg.Connection, repo_id: int) -> dict[str, int]:
    return dict(list_files(conn, repo_id))


def iter_file_contents(
    conn: psycopg.Connection, repo_id: int, path_prefix: str, limit: int
) -> list[tuple[str, str]]:
    rows = conn.execute(
        "SELECT path, content FROM files WHERE repo_id = %s AND path LIKE %s "
        "ORDER BY path LIMIT %s",
        (repo_id, _like_prefix(path_prefix), limit),
    ).fetchall()
    return [(r[0], r[1]) for r in rows]


def _like_prefix(prefix: str) -> str:
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped + "%"


def find_symbols(
    conn: psycopg.Connection, repo_id: int, name: str, limit: int = 20
) -> list[dict[str, Any]]:
    """Definitions whose symbol name matches exactly (case-insensitive) first, then by prefix."""
    lowered = name.lower()
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT DISTINCT ON (path, start_line) path, start_line, end_line, symbol_name,
                parent_symbol, kind, signature,
                CASE WHEN lower(symbol_name) = %s THEN 0 ELSE 1 END AS exactness
            FROM chunks
            WHERE repo_id = %s AND chunker = 'ast'
              AND (lower(symbol_name) = %s OR lower(symbol_name) LIKE %s)
            ORDER BY path, start_line
            """,
            (lowered, repo_id, lowered, _like_prefix(lowered)),
        )
        rows = cur.fetchall()
    rows.sort(key=lambda r: (r["exactness"], r["path"], r["start_line"]))
    return rows[:limit]


def definition_ranges(
    conn: psycopg.Connection, repo_id: int, path: str, symbol: str
) -> list[tuple[int, int]]:
    """Line ranges of a definition (`name` or `Parent.name`) in one file, from the AST index.

    A large class is stored as a header chunk plus method chunks; its range is widened to
    cover all of them.
    """
    parent, _, name = symbol.rpartition(".")
    rows = conn.execute(
        """
        SELECT start_line, end_line, kind FROM chunks
        WHERE repo_id = %s AND chunker = 'ast' AND path = %s AND symbol_name = %s
          AND (%s = '' OR parent_symbol = %s)
        ORDER BY start_line
        """,
        (repo_id, path, name, parent, parent),
    ).fetchall()
    ranges = [(int(r[0]), int(r[1])) for r in rows]
    if any(r[2] == "class_header" for r in rows):
        members = conn.execute(
            "SELECT min(start_line), max(end_line) FROM chunks WHERE repo_id = %s "
            "AND chunker = 'ast' AND path = %s AND parent_symbol = %s",
            (repo_id, path, name),
        ).fetchone()
        if members and members[0] is not None:
            start = min(r[0] for r in ranges)
            ranges = [(start, max(int(members[1]), max(r[1] for r in ranges)))]
    return ranges


# ---------------------------------------------------------------------------
# Query logs and stats
# ---------------------------------------------------------------------------


def insert_query_log(conn: psycopg.Connection, **fields: Any) -> int:
    json_fields = {"citations", "retrieved", "tool_calls", "stage_ms"}
    cols = list(fields)
    values = [json.dumps(fields[c]) if c in json_fields else fields[c] for c in cols]
    placeholders = ", ".join(["%s"] * len(cols))
    row = conn.execute(
        f"INSERT INTO query_logs ({', '.join(cols)}) VALUES ({placeholders}) RETURNING id",
        values,
    ).fetchone()
    assert row is not None
    return int(row[0])


def spend_today_usd(conn: psycopg.Connection) -> float:
    row = conn.execute(
        "SELECT COALESCE(SUM(cost_usd), 0) FROM query_logs "
        "WHERE created_at >= date_trunc('day', now())"
    ).fetchone()
    return float(row[0]) if row else 0.0


def stats_summary(conn: psycopg.Connection) -> dict[str, Any]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT mode,
                count(*) AS questions,
                avg(cost_usd)::float AS mean_cost_usd,
                sum(cost_usd)::float AS total_cost_usd,
                percentile_cont(0.5) WITHIN GROUP (ORDER BY total_ms)::float AS p50_ms,
                percentile_cont(0.95) WITHIN GROUP (ORDER BY total_ms)::float AS p95_ms,
                sum(cache_read_tokens)::float
                    / NULLIF(sum(input_tokens + cache_read_tokens + cache_write_tokens), 0)
                    AS cache_hit_rate
            FROM query_logs GROUP BY mode ORDER BY mode
            """
        )
        by_mode = cur.fetchall()
        cur.execute("SELECT count(*) AS repos FROM repos WHERE status = 'ready'")
        repos_row = cur.fetchone() or {"repos": 0}
    return {"by_mode": by_mode, "ready_repos": repos_row["repos"]}

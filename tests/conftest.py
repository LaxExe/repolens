"""Shared test setup.

- Unit tests use fake embedders/rerankers/LLMs and never touch the network.
- Integration tests use a separate `repolens_test` database (created automatically) and a
  small embedding dimension so they run fast. They are skipped if Postgres is not running.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

# Configure settings for tests BEFORE anything caches them. Real env vars for API keys are
# blanked so no test can accidentally spend money.
_BASE_URL = os.environ.get("DATABASE_URL", "postgresql://repolens:repolens@localhost:5432/repolens")
TEST_DB_NAME = "repolens_test"
TEST_DB_URL = _BASE_URL.rsplit("/", 1)[0] + "/" + TEST_DB_NAME

os.environ.update(
    {
        "DATABASE_URL": TEST_DB_URL,
        "EMBEDDING_PROVIDER": "fake",
        "RERANK_PROVIDER": "fake",
        "DEFAULT_STRATEGY": "hybrid_rerank",
        "EMBEDDING_DIM": "64",
        "ANTHROPIC_API_KEY": "",
        "GEMINI_API_KEY": "",
        "VOYAGE_API_KEY": "",
        "GITHUB_TOKEN": "",
    }
)

from repolens.config import get_settings  # noqa: E402
from repolens.db.connection import close_pool, init_db  # noqa: E402

get_settings.cache_clear()

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE_REPO = FIXTURES / "sample_repo"


def _ensure_test_database() -> bool:
    try:
        with psycopg.connect(_BASE_URL, autocommit=True, connect_timeout=3) as conn:
            exists = conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB_NAME,)
            ).fetchone()
            if not exists:
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEST_DB_NAME)))
        return True
    except psycopg.OperationalError:
        return False


@pytest.fixture(scope="session")
def database() -> Iterator[str]:
    if not _ensure_test_database():
        pytest.skip("Postgres is not running (start it with `make db-up`)")
    # Recreate tables so schema changes are always picked up.
    with psycopg.connect(TEST_DB_URL, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS query_logs, index_jobs, chunks, files, repos CASCADE")
    init_db(TEST_DB_URL)
    yield TEST_DB_URL
    close_pool()


@pytest.fixture
def db(database: str) -> Iterator[str]:
    """A clean database for each test."""
    with psycopg.connect(database, autocommit=True) as conn:
        conn.execute(
            "TRUNCATE query_logs, index_jobs, chunks, files, repos RESTART IDENTITY CASCADE"
        )
    yield database


SAMPLE_SHA = "c" * 40


@pytest.fixture
def fake_github(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Make 'cloning' copy the fixture repo and skip GitHub API calls."""
    from repolens.ingest import pipeline

    @contextmanager
    def fake_clone(ref, sha):
        dest = tmp_path / "clone"
        shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(SAMPLE_REPO, dest)
        yield dest

    monkeypatch.setattr(pipeline, "temporary_clone", fake_clone)
    monkeypatch.setattr(pipeline, "fetch_metadata", lambda ref: None)
    monkeypatch.setattr(pipeline, "resolve_commit", lambda ref, sha=None: sha or SAMPLE_SHA)


@pytest.fixture
def sample_repo(db: str, fake_github):
    """The sample repo, indexed with both chunkers."""
    from repolens.ingest import pipeline

    return pipeline.index_repository("acme/sample", chunkers=["ast", "fixed"])


@pytest.fixture
def fake_llm():
    from repolens.generation.llm import set_llm
    from tests.fakes import FakeLLM

    llm = FakeLLM()
    set_llm(llm)
    yield llm
    set_llm(None)

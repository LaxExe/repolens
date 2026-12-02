"""Indexing the sample repo into a real Postgres (clone step bypassed, fake embedder)."""

from __future__ import annotations

import shutil
from contextlib import contextmanager
from pathlib import Path

import pytest

from repolens.db import queries
from repolens.db.connection import connection
from repolens.ingest import pipeline
from repolens.worker import Worker

pytestmark = pytest.mark.integration

SAMPLE = Path(__file__).parents[1] / "fixtures" / "sample_repo"
SHA = "c" * 40


@pytest.fixture
def fake_github(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Make 'cloning' copy the fixture repo and skip GitHub API calls."""

    @contextmanager
    def fake_clone(ref, sha):
        dest = tmp_path / "clone"
        shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(SAMPLE, dest)
        yield dest

    monkeypatch.setattr(pipeline, "temporary_clone", fake_clone)
    monkeypatch.setattr(pipeline, "fetch_metadata", lambda ref: None)
    monkeypatch.setattr(pipeline, "resolve_commit", lambda ref, sha=None: sha or SHA)


def test_index_and_cache_hit(db: str, fake_github) -> None:
    stages: list[str] = []
    repo = pipeline.index_repository(
        "acme/sample", progress=lambda stage, done, total: stages.append(stage)
    )
    assert repo.status == "ready" and repo.chunkers == ["ast"]
    assert repo.file_count == 5 and repo.chunk_count and repo.chunk_count > 20
    assert "Key definitions" in (repo.repo_map or "")
    assert stages[0] == "cloning" and stages[-1] == "done"

    with connection() as conn:
        f = queries.get_file(conn, repo.id, "app/auth.py")
        assert f is not None and "class AuthService" in f.content
        assert queries.keyword_search(conn, repo.id, "ast", "login", 5)

    # Same commit again: no work is done.
    calls: list[str] = []
    again = pipeline.index_repository("acme/sample", progress=lambda s, d, t: calls.append(s))
    assert again.id == repo.id and calls == []

    # Asking for the baseline too re-indexes and keeps both chunkers.
    both = pipeline.index_repository("acme/sample", chunkers=["fixed"])
    assert both.chunkers == ["ast", "fixed"]


def test_worker_processes_job(db: str, fake_github) -> None:
    repo = pipeline.prepare_repo("acme/sample")
    with connection() as conn:
        job_id = queries.enqueue_index_job(conn, repo.id, ["ast"])
    worker = Worker()
    assert worker.run_once() is True
    assert worker.run_once() is False
    with connection() as conn:
        job = queries.get_latest_job(conn, repo.id)
        ready = queries.get_repo(conn, repo.id)
    assert job is not None and job.id == job_id and job.status == "done"
    assert job.progress["stage"] == "done"
    assert ready is not None and ready.status == "ready"


def test_failed_index_marks_repo_failed(db: str, fake_github, monkeypatch) -> None:
    monkeypatch.setattr(pipeline, "iter_indexable_files", lambda root: iter(()))
    repo = pipeline.prepare_repo("acme/sample")
    with pytest.raises(ValueError, match="No indexable"):
        pipeline.index_repo(repo)
    with connection() as conn:
        failed = queries.get_repo(conn, repo.id)
    assert failed is not None and failed.status == "failed"

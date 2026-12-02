"""Request and response models for the JSON API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from repolens.db.queries import JobRow, RepoRow

MAX_QUESTION_CHARS = 1000

RepoState = Literal["pending", "queued", "indexing", "ready", "failed"]


class SubmitRepoIn(BaseModel):
    url: str = Field(min_length=1, max_length=300)


class SubmitRepoOut(BaseModel):
    repo_id: int
    slug: str
    status: RepoState


class AskIn(BaseModel):
    question: str = Field(max_length=MAX_QUESTION_CHARS)
    mode: Literal["rag", "agent"] = "rag"
    strategy: str | None = None

    @field_validator("question")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("question must not be empty")
        return value


class RepoOut(BaseModel):
    id: int
    slug: str
    owner: str
    name: str
    commit_sha: str
    short_sha: str
    description: str | None
    status: RepoState
    error: str | None
    file_count: int | None
    chunk_count: int | None
    chunkers: list[str]
    github_url: str
    indexed_at: datetime | None
    progress: dict[str, Any] | None = None


def repo_state(repo: RepoRow, job: JobRow | None) -> RepoState:
    """One status for the UI, combining the repo row and its latest indexing job."""
    if repo.status == "ready" and "ast" in repo.chunkers:
        return "ready"
    if job is not None and job.status == "queued":
        return "queued"
    if repo.status == "indexing" or (job is not None and job.status == "running"):
        return "indexing"
    if repo.status == "failed" or (job is not None and job.status == "failed"):
        return "failed"
    return "pending"


def repo_out(repo: RepoRow, job: JobRow | None = None) -> RepoOut:
    state = repo_state(repo, job)
    return RepoOut(
        id=repo.id,
        slug=repo.slug,
        owner=repo.owner,
        name=repo.name,
        commit_sha=repo.commit_sha,
        short_sha=repo.short_sha,
        description=repo.description,
        status=state,
        error=(repo.error or (job.error if job else None)) if state == "failed" else None,
        file_count=repo.file_count,
        chunk_count=repo.chunk_count,
        chunkers=list(repo.chunkers),
        github_url=f"https://github.com/{repo.slug}/tree/{repo.commit_sha}",
        indexed_at=repo.indexed_at,
        progress=job.progress if job is not None and state in {"queued", "indexing"} else None,
    )

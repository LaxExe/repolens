"""JSON + Server-Sent Events API.

POST /api/repos                 submit a GitHub URL -> reuse an index or queue a job
GET  /api/repos                 recently indexed repositories
GET  /api/repos/{id}            status, counts and indexing progress
GET  /api/repos/{id}/events     SSE: indexing progress until ready or failed
POST /api/repos/{id}/ask        SSE: stage, sources, tool, token, done | error
GET  /api/stats                 usage aggregates from query_logs
GET  /healthz                   database ping
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from repolens.agent.runner import run_agent
from repolens.config import get_settings
from repolens.db import queries
from repolens.db.connection import connection
from repolens.generation.answerer import answer_rag
from repolens.ingest.github import InvalidRepoURL, RepoRejected, parse_github_url
from repolens.ingest.pipeline import needs_indexing, prepare_repo
from repolens.retrieval.strategies import STRATEGIES
from repolens.web.rate_limit import budget_guard, client_key
from repolens.web.schemas import (
    AskIn,
    RepoOut,
    SubmitRepoIn,
    SubmitRepoOut,
    repo_out,
    repo_state,
)
from repolens.web.sse import KEEPALIVE, KEEPALIVE_SECONDS, format_sse, stream_events

log = logging.getLogger(__name__)
router = APIRouter()

WEB_CHUNKERS = ["ast"]
# A version indexed this recently is reused without asking GitHub for the latest commit.
REUSE_WITHIN = timedelta(hours=24)
EVENTS_POLL_SECONDS = 1.0
EVENTS_MAX_SECONDS = 20 * 60

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _load(repo_id: int) -> tuple[queries.RepoRow, queries.JobRow | None]:
    with connection() as conn:
        repo = queries.get_repo(conn, repo_id)
        if repo is None:
            raise HTTPException(status_code=404, detail="Repository not found")
        return repo, queries.get_latest_job(conn, repo_id)


@router.post("/api/repos", response_model=SubmitRepoOut)
def submit_repo(body: SubmitRepoIn, request: Request) -> Any:
    try:
        ref = parse_github_url(body.url)
    except InvalidRepoURL as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    with connection() as conn:
        recent = queries.find_latest_ready_repo(conn, ref.owner, ref.name)
    if (
        recent is not None
        and "ast" in recent.chunkers
        and recent.indexed_at is not None
        and datetime.now(UTC) - recent.indexed_at < REUSE_WITHIN
    ):
        return SubmitRepoOut(repo_id=recent.id, slug=recent.slug, status="ready")

    # Anything past this point talks to GitHub and may start an indexing job.
    request.app.state.index_limiter.check(client_key(request))
    try:
        repo = prepare_repo(ref.https_url)
    except (InvalidRepoURL, RepoRejected) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except RuntimeError as exc:
        log.warning("Could not resolve %s: %s", ref.slug, exc)
        raise HTTPException(
            status_code=502, detail="Could not reach that repository on GitHub"
        ) from None

    if not needs_indexing(repo, WEB_CHUNKERS):
        return SubmitRepoOut(repo_id=repo.id, slug=repo.slug, status="ready")
    with connection() as conn:
        queries.enqueue_index_job(conn, repo.id, WEB_CHUNKERS)
        job = queries.get_latest_job(conn, repo.id)
    status = repo_state(repo, job)
    return JSONResponse(
        SubmitRepoOut(repo_id=repo.id, slug=repo.slug, status=status).model_dump(),
        status_code=202,
    )


@router.get("/api/repos", response_model=list[RepoOut])
def list_ready_repos(limit: int = 20) -> list[RepoOut]:
    with connection() as conn:
        repos = queries.list_repos(conn, limit=min(max(limit, 1), 100), ready_only=True)
    return [repo_out(r) for r in repos]


@router.get("/api/repos/{repo_id}", response_model=RepoOut)
def get_repo_status(repo_id: int) -> RepoOut:
    return repo_out(*_load(repo_id))


@router.get("/api/repos/{repo_id}/events")
async def repo_events(repo_id: int, request: Request) -> StreamingResponse:
    await asyncio.to_thread(_load, repo_id)  # 404 before the stream starts

    async def events() -> AsyncIterator[str]:
        started = last_ping = time.monotonic()
        last: dict[str, Any] | None = None
        while time.monotonic() - started < EVENTS_MAX_SECONDS:
            if await request.is_disconnected():
                return
            out = repo_out(*await asyncio.to_thread(_load, repo_id))
            payload = {"status": out.status, "progress": out.progress, "error": out.error}
            if payload != last:
                last = payload
                last_ping = time.monotonic()
                if out.status in {"ready", "failed"}:
                    yield format_sse(out.status, out.model_dump(mode="json"))
                    return
                yield format_sse("progress", payload)
            elif time.monotonic() - last_ping > KEEPALIVE_SECONDS:
                last_ping = time.monotonic()
                yield KEEPALIVE
            await asyncio.sleep(EVENTS_POLL_SECONDS)
        yield format_sse("timeout", {"message": "Still indexing; refresh to keep waiting."})

    return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)


def _logged(
    events: Iterator[tuple[str, dict[str, Any]]], slug: str, mode: str, strategy: str | None
):
    """Pass events through, logging one line per finished question."""
    for event, data in events:
        if event == "done":
            log.info(
                "question repo=%s mode=%s strategy=%s status=%s tokens_in=%s tokens_out=%s "
                "cost=$%.4f ms=%s",
                slug, mode, strategy, data.get("status"), data["tokens"]["input"],
                data["tokens"]["output"], data["cost_usd"], data.get("total_ms"),
            )  # fmt: skip
        elif event == "error":
            log.warning(
                "question failed repo=%s mode=%s strategy=%s: %s",
                slug, mode, strategy, data.get("message"),
            )  # fmt: skip
        yield event, data


@router.post("/api/repos/{repo_id}/ask")
def ask(repo_id: int, body: AskIn, request: Request) -> StreamingResponse:
    repo, job = _load(repo_id)
    if repo_state(repo, job) != "ready":
        raise HTTPException(status_code=409, detail="This repository is not indexed yet")

    strategy = None
    if body.mode == "rag":
        strategy = body.strategy or get_settings().default_strategy
        if strategy not in STRATEGIES:
            raise HTTPException(status_code=422, detail=f"Unknown strategy {strategy!r}")
        if STRATEGIES[strategy].chunker not in repo.chunkers:
            raise HTTPException(
                status_code=422,
                detail=f"Strategy {strategy!r} needs the {STRATEGIES[strategy].chunker!r} "
                "index, which this repository doesn't have",
            )

    key = client_key(request)
    request.app.state.ask_limiter.check(key)
    budget_guard()

    if body.mode == "agent":
        events = run_agent(repo, body.question, client_ip_hash=key)
    else:
        events = answer_rag(repo, body.question, strategy, client_ip_hash=key)
    return StreamingResponse(
        stream_events(_logged(events, repo.slug, body.mode, strategy)),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.get("/api/stats")
def stats() -> dict[str, Any]:
    with connection() as conn:
        summary = queries.stats_summary(conn)
        summary["spend_today_usd"] = round(queries.spend_today_usd(conn), 4)
    summary["daily_budget_usd"] = get_settings().daily_budget_usd
    return summary


@router.get("/healthz")
def healthz() -> dict[str, str]:
    try:
        with connection() as conn:
            conn.execute("SELECT 1")
    except Exception as exc:
        log.warning("Health check failed: %s", exc)
        raise HTTPException(status_code=503, detail="database unavailable") from None
    return {"status": "ok"}

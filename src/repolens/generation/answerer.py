"""RAG mode, end to end:

    budget check -> retrieve -> build context -> stream from Claude -> validate citations -> log

`answer_rag` is a generator of (event, data) pairs so the web app can forward them as
Server-Sent Events and the CLI can print them as they arrive:

    ("stage",   {"stage": "retrieving"})
    ("sources", {"chunks": [...]})           # what was retrieved, with ranks and scores
    ("token",   {"text": "..."})             # streamed answer text
    ("done",    {...answer, citations, cost, latency...})
    ("error",   {"message": "..."})
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

from repolens.config import get_settings
from repolens.db import queries
from repolens.db.connection import connection
from repolens.generation.citations import parse_citations, render_answer_html, validate
from repolens.generation.context_builder import build_context
from repolens.generation.llm import Completed, LLMError, TextDelta, get_llm
from repolens.generation.prompts import RAG_SYSTEM, RAG_USER_TEMPLATE, REFUSAL_MESSAGE
from repolens.models import Answer, Usage
from repolens.observability.costs import total_cost
from repolens.observability.query_log import log_query, retrieved_summary, spend_today_usd
from repolens.observability.timing import StageTimer
from repolens.retrieval.reranker import get_reranker
from repolens.retrieval.retriever import retrieve

log = logging.getLogger(__name__)

Event = tuple[str, dict[str, Any]]


class BudgetExceeded(RuntimeError):
    pass


def check_budget() -> None:
    settings = get_settings()
    if spend_today_usd() >= settings.daily_budget_usd:
        raise BudgetExceeded(
            "RepoLens has reached its daily usage budget. Please try again tomorrow."
        )


def answer_to_dict(answer: Answer) -> dict[str, Any]:
    return {
        "answer": answer.text,
        "html": answer.html,
        "citations": [c.to_dict() for c in answer.citations],
        "valid_citations": sum(c.valid for c in answer.citations),
        "cost_usd": round(answer.cost_usd, 5),
        "stage_ms": answer.stage_ms,
        "tokens": {
            "input": answer.usage.input_tokens,
            "output": answer.usage.output_tokens,
            "cache_read": answer.usage.cache_read_tokens,
            "cache_write": answer.usage.cache_write_tokens,
        },
        "status": answer.status,
        "model": answer.model,
        "query_id": answer.query_id,
        "tool_calls": answer.tool_calls,
    }


def finalize(
    repo: queries.RepoRow,
    text: str,
    evidence,
    usage: Usage,
    model: str | None,
    timer: StageTimer,
    status: str = "ok",
) -> Answer:
    """Shared by RAG and agent modes: validate citations, render HTML, compute cost."""
    settings = get_settings()
    with connection() as conn:
        line_counts = queries.file_line_counts(conn, repo.id)
    citations = validate(
        parse_citations(text),
        evidence,
        line_counts,
        owner=repo.owner,
        name=repo.name,
        sha=repo.commit_sha,
    )
    cost = total_cost(usage, model or settings.llm_model, settings.embedding_model,
                      get_reranker().model)  # fmt: skip
    return Answer(
        text=text,
        html=render_answer_html(text, citations),
        citations=citations,
        usage=usage,
        cost_usd=cost,
        stage_ms=dict(timer.ms),
        status=status,
        model=model,
    )


def answer_rag(
    repo: queries.RepoRow,
    question: str,
    strategy: str | None = None,
    client_ip_hash: str | None = None,
    log_to_db: bool = True,
) -> Iterator[Event]:
    settings = get_settings()
    strategy = strategy or settings.default_strategy
    timer = StageTimer()
    try:
        check_budget()
    except BudgetExceeded as exc:
        yield ("error", {"message": str(exc), "status": "budget_exceeded"})
        return

    yield ("stage", {"stage": "retrieving"})
    try:
        retrieval = retrieve(repo.id, question, strategy, timer=timer)
    except Exception as exc:
        log.exception("Retrieval failed")
        yield ("error", {"message": f"Retrieval failed: {exc}"})
        return
    yield ("sources", {"chunks": retrieved_summary(retrieval.chunks)})

    context = build_context(retrieval.chunks, settings.context_token_budget)
    user = RAG_USER_TEMPLATE.format(
        slug=repo.slug,
        short_sha=repo.short_sha,
        repo_map=repo.repo_map or "",
        excerpts=context.text or "(no matching code was found)",
        question=question,
    )

    yield ("stage", {"stage": "generating"})
    usage = Usage()
    usage += retrieval.usage
    parts: list[str] = []
    response = None
    try:
        with timer.stage("llm"):
            for event in get_llm().stream_text(RAG_SYSTEM, user, settings.llm_effort_rag):
                if isinstance(event, TextDelta):
                    timer.mark("first_token")
                    parts.append(event.text)
                    yield ("token", {"text": event.text})
                elif isinstance(event, Completed):
                    response = event.response
    except LLMError as exc:
        yield ("error", {"message": str(exc), "retryable": exc.retryable})
        return

    status = "ok"
    text = "".join(parts)
    model = None
    if response is not None:
        usage += response.usage
        model = response.model
        if response.stop_reason == "refusal":
            status, text = "refused", REFUSAL_MESSAGE
        elif response.stop_reason == "max_tokens":
            text += "\n\n_(answer truncated)_"

    answer = finalize(repo, text, context.evidence, usage, model, timer, status)
    answer.retrieved = retrieval.chunks
    total_ms = timer.elapsed_ms()
    if log_to_db:
        answer.query_id = log_query(
            answer,
            repo_id=repo.id,
            mode="rag",
            strategy=strategy,
            question=question,
            total_ms=total_ms,
            client_ip_hash=client_ip_hash,
        )
    data = answer_to_dict(answer)
    data["total_ms"] = total_ms
    yield ("done", data)

"""Record every question in `query_logs`: tokens, cost, per-stage latency, what was retrieved.

These rows power the /stats page, the daily budget cap, and debugging ("why did it answer
that?": look at which chunks were retrieved and at what rank).
"""

from __future__ import annotations

from typing import Any

from repolens.db import queries
from repolens.db.connection import connection
from repolens.models import Answer, RetrievedChunk


def retrieved_summary(chunks: list[RetrievedChunk]) -> list[dict[str, Any]]:
    return [
        {
            "chunk_id": c.chunk_id,
            "path": c.path,
            "start_line": c.start_line,
            "end_line": c.end_line,
            "symbol": c.label,
            "kind": c.kind,
            "score": round(c.score, 4),
            "ranks": c.ranks,
        }
        for c in chunks
    ]


def log_query(
    answer: Answer,
    *,
    repo_id: int | None,
    mode: str,
    strategy: str | None,
    question: str,
    total_ms: int,
    client_ip_hash: str | None = None,
    error: str | None = None,
) -> int:
    u = answer.usage
    with connection() as conn:
        return queries.insert_query_log(
            conn,
            repo_id=repo_id,
            mode=mode,
            strategy=strategy,
            model=answer.model,
            question=question,
            answer=answer.text,
            citations=[c.to_dict() for c in answer.citations],
            retrieved=retrieved_summary(answer.retrieved),
            tool_calls=answer.tool_calls,
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            cache_read_tokens=u.cache_read_tokens,
            cache_write_tokens=u.cache_write_tokens,
            embed_tokens=u.embed_tokens,
            rerank_tokens=u.rerank_tokens,
            cost_usd=round(answer.cost_usd, 6),
            stage_ms=answer.stage_ms,
            total_ms=total_ms,
            status=answer.status,
            error=error,
            client_ip_hash=client_ip_hash,
        )


def spend_today_usd() -> float:
    with connection() as conn:
        return queries.spend_today_usd(conn)

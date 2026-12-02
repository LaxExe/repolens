"""Run a retrieval strategy end to end:

    embed question -> vector search ┐
    keyword search ─────────────────┴-> RRF fusion -> load chunks -> rerank -> top k

Every returned chunk records its rank at each stage (e.g. {"vector": 3, "keyword": 1,
"rerank": 1}) and every stage is timed, so the UI, logs and evals can show *why* a chunk
was chosen and where time went.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from repolens.config import get_settings
from repolens.db import queries
from repolens.db.connection import connection
from repolens.embeddings import get_embedder
from repolens.models import RetrievedChunk, Usage
from repolens.observability.timing import StageTimer
from repolens.retrieval.fusion import reciprocal_rank_fusion
from repolens.retrieval.keyword_search import keyword_search
from repolens.retrieval.reranker import get_reranker
from repolens.retrieval.strategies import Strategy, get_strategy
from repolens.retrieval.vector_search import vector_search


@dataclass
class RetrievalResult:
    chunks: list[RetrievedChunk]
    usage: Usage = field(default_factory=Usage)
    stage_ms: dict[str, int] = field(default_factory=dict)
    strategy: str = ""


def retrieve(
    repo_id: int,
    question: str,
    strategy: Strategy | str | None = None,
    top_k: int | None = None,
    timer: StageTimer | None = None,
) -> RetrievalResult:
    settings = get_settings()
    if isinstance(strategy, Strategy):
        strat = strategy
    else:
        strat = get_strategy(strategy or settings.default_strategy)
    top_k = top_k or settings.final_top_k
    n = settings.candidates_per_retriever
    timer = timer or StageTimer()
    usage = Usage()
    ranked: dict[str, list[int]] = {}

    with connection() as conn:
        if strat.use_vector:
            with timer.stage("embed"):
                embedded = get_embedder().embed_query(question)
            usage.embed_tokens += embedded.tokens
            with timer.stage("vector"):
                ranked["vector"] = vector_search(
                    conn, repo_id, strat.chunker, embedded.vectors[0], n
                )
        if strat.use_keyword:
            with timer.stage("keyword"):
                ranked["keyword"] = keyword_search(conn, repo_id, strat.chunker, question, n)

        with timer.stage("fusion"):
            fused = reciprocal_rank_fusion(ranked)
            pool_size = max(settings.rerank_input, top_k) if strat.use_rerank else top_k
            pool = fused[:pool_size]
            rows = queries.get_chunks_by_ids(conn, [f.chunk_id for f in pool])

    candidates: list[RetrievedChunk] = []
    for f in pool:
        chunk = rows.get(f.chunk_id)
        if chunk is None:
            continue
        chunk.score = f.score
        chunk.ranks = dict(f.ranks)
        candidates.append(chunk)

    if strat.use_rerank and candidates:
        reranker = get_reranker()
        with timer.stage("rerank"):
            result = reranker.rerank(question, [c.embed_text for c in candidates], top_k)
        usage.rerank_tokens += result.tokens
        reranked = []
        for position, (index, score) in enumerate(result.results, start=1):
            chunk = candidates[index]
            chunk.score = score
            chunk.ranks["rerank"] = position
            reranked.append(chunk)
        candidates = reranked

    return RetrievalResult(
        chunks=candidates[:top_k], usage=usage, stage_ms=dict(timer.ms), strategy=strat.name
    )

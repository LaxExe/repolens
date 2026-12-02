"""Rerankers re-score candidate chunks by reading the question and each chunk together.

Why: vector search compares two vectors that were computed separately (fast, but shallow).
A cross-encoder reranker reads the question *and* the chunk in one pass and judges how well
the chunk answers it (slower, but much more precise). So cheap search narrows the field to
~40 candidates and the reranker picks the best few.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from typing import Protocol

from repolens.config import get_settings, require
from repolens.ingest.fixed_chunker import estimate_tokens
from repolens.retrieval.tokenize import STOPWORDS, words

MAX_DOC_CHARS = 8000  # about 2,000 tokens per candidate


@dataclass
class RerankResult:
    results: list[tuple[int, float]]  # (index into the documents list, relevance score)
    tokens: int


class Reranker(Protocol):
    model: str

    def rerank(self, query: str, documents: Sequence[str], top_k: int) -> RerankResult: ...


def _truncate(docs: Sequence[str]) -> list[str]:
    return [d[:MAX_DOC_CHARS] for d in docs]


class VoyageReranker:
    def __init__(self, model: str) -> None:
        import voyageai

        self.model = model
        api_key = require(get_settings().voyage_api_key, "VOYAGE_API_KEY")
        self._client = voyageai.Client(api_key=api_key, max_retries=3)

    def rerank(self, query: str, documents: Sequence[str], top_k: int) -> RerankResult:
        if not documents:
            return RerankResult([], 0)
        result = self._client.rerank(
            query, _truncate(documents), model=self.model, top_k=top_k, truncation=True
        )
        return RerankResult(
            [(r.index, float(r.relevance_score)) for r in result.results],
            int(result.total_tokens),
        )


class LocalCrossEncoderReranker:
    """Optional open-source cross-encoder (install with `uv sync --extra local`)."""

    def __init__(self, model: str) -> None:
        try:
            from sentence_transformers import CrossEncoder
        except ImportError as exc:  # pragma: no cover - optional extra
            raise RuntimeError("Local reranking needs: uv sync --extra local") from exc
        self.model = model
        self._model = CrossEncoder(model)

    def rerank(self, query: str, documents: Sequence[str], top_k: int) -> RerankResult:
        docs = _truncate(documents)
        scores = self._model.predict([(query, d) for d in docs]) if docs else []
        order = sorted(range(len(docs)), key=lambda i: -float(scores[i]))[:top_k]
        tokens = sum(estimate_tokens(query + d) for d in docs)
        return RerankResult([(i, float(scores[i])) for i in order], tokens)


class NoopReranker:
    """Keeps the incoming order (used when RERANK_PROVIDER=none)."""

    model = "none"

    def rerank(self, query: str, documents: Sequence[str], top_k: int) -> RerankResult:
        n = min(top_k, len(documents))
        return RerankResult([(i, 1.0 - i / max(n, 1)) for i in range(n)], 0)


class FakeReranker:
    """Offline reranker for tests: score = share of question words found in the document."""

    model = "fake"

    def rerank(self, query: str, documents: Sequence[str], top_k: int) -> RerankResult:
        q = {w for w in words(query) if w not in STOPWORDS}
        scored = []
        for i, doc in enumerate(documents):
            d = set(words(doc))
            scored.append((i, len(q & d) / max(len(q), 1)))
        scored.sort(key=lambda x: (-x[1], x[0]))
        return RerankResult(scored[:top_k], 0)


@cache
def get_reranker() -> Reranker:
    settings = get_settings()
    match settings.rerank_provider:
        case "fake":
            return FakeReranker()
        case "none":
            return NoopReranker()
        case "local":
            return LocalCrossEncoderReranker(settings.local_rerank_model)
        case _:
            return VoyageReranker(settings.rerank_model)

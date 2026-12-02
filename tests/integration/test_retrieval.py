"""Retrieval over the indexed sample repo (fake embedder and reranker)."""

from __future__ import annotations

import pytest

from repolens.ingest import pipeline
from repolens.retrieval.retriever import retrieve

pytestmark = pytest.mark.integration


@pytest.fixture
def sample_repo_id(db: str, fake_github) -> int:
    return pipeline.index_repository("acme/sample", chunkers=["ast", "fixed"]).id


def test_keyword_finds_exact_identifier(sample_repo_id: int) -> None:
    result = retrieve(sample_repo_id, "Where is open_connection defined?", "hybrid", top_k=3)
    assert result.chunks[0].symbol_name == "open_connection"
    assert result.chunks[0].ranks.get("keyword") == 1


def test_hybrid_rerank_records_every_stage(sample_repo_id: int) -> None:
    result = retrieve(sample_repo_id, "How does login check the password hash?", "hybrid_rerank")
    top = result.chunks[0]
    assert top.path == "app/auth.py"
    assert {"vector", "keyword", "rerank"} & set(top.ranks)
    assert "rerank" in top.ranks
    assert {"embed", "vector", "keyword", "rerank"} <= set(result.stage_ms)
    assert result.usage.embed_tokens > 0
    assert len(result.chunks) <= 8


def test_baseline_uses_fixed_chunks(sample_repo_id: int) -> None:
    result = retrieve(sample_repo_id, "password hash", "baseline", top_k=3)
    assert result.chunks and all(c.kind in {"window", "section"} for c in result.chunks)

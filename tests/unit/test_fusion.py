"""Reciprocal Rank Fusion matches a hand calculation."""

from __future__ import annotations

import pytest

from repolens.retrieval.fusion import reciprocal_rank_fusion


def test_rrf_math() -> None:
    fused = reciprocal_rank_fusion({"vector": [10, 20, 30], "keyword": [30, 40]}, k=60)
    scores = {f.chunk_id: f.score for f in fused}
    assert scores[30] == pytest.approx(1 / 63 + 1 / 61)  # in both lists: wins
    assert scores[10] == pytest.approx(1 / 61)
    assert scores[40] == pytest.approx(1 / 62)
    assert [f.chunk_id for f in fused] == [30, 10, 20, 40]  # 20 and 40 tie; lower id first
    top = fused[0]
    assert top.chunk_id == 30 and top.ranks == {"vector": 3, "keyword": 1}


def test_rrf_ties_are_deterministic() -> None:
    fused = reciprocal_rank_fusion({"a": [1, 2], "b": [2, 1]})
    assert [f.chunk_id for f in fused] == [1, 2]


def test_rrf_empty() -> None:
    assert reciprocal_rank_fusion({}) == []

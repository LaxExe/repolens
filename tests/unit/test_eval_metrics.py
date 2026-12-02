"""Retrieval metrics match ranges by overlap and count each expected item once."""

from __future__ import annotations

import pytest

from repolens.evals.metrics import (
    Span,
    Target,
    dedupe_spans,
    mean,
    percentile,
    recall_at_k,
    reciprocal_rank,
)

AUTH = Target("app/auth.py", ((40, 60),))
DB = Target("app/db.py")  # whole file counts


def test_target_matches_on_overlap_only() -> None:
    assert AUTH.matches(Span("app/auth.py", 55, 80))
    assert AUTH.matches(Span("app/auth.py", 1, 40))
    assert not AUTH.matches(Span("app/auth.py", 61, 90))
    assert not AUTH.matches(Span("app/other.py", 40, 60))
    assert DB.matches(Span("app/db.py", 500, 510))


def test_recall_at_k() -> None:
    retrieved = [
        Span("README.md", 1, 10),
        Span("app/auth.py", 45, 50),
        Span("app/auth.py", 50, 58),  # second hit on the same target counts once
        Span("app/db.py", 1, 5),
    ]
    assert recall_at_k(retrieved, [AUTH, DB], 2) == 0.5
    assert recall_at_k(retrieved, [AUTH, DB], 4) == 1.0
    assert recall_at_k(retrieved, [], 4) == 0.0


def test_reciprocal_rank() -> None:
    assert reciprocal_rank([Span("x", 1, 2), Span("app/db.py", 1, 2)], [DB]) == 0.5
    assert reciprocal_rank([Span("x", 1, 2)], [DB]) == 0.0


def test_dedupe_keeps_first_occurrence_order() -> None:
    a, b = Span("a", 1, 2), Span("b", 1, 2)
    assert dedupe_spans([a, b, a]) == [a, b]


def test_percentile_and_mean() -> None:
    assert percentile([1, 2, 3, 4], 50) == pytest.approx(2.5)
    assert percentile([10], 95) == 10
    assert percentile([], 50) == 0.0
    assert mean([1, 2, 3]) == 2
    assert mean([]) == 0.0

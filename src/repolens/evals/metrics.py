"""Retrieval and answer metrics.

Matching rule: every expected item is turned into line ranges first (a symbol is looked up
in the AST index of the pinned commit). A retrieved range "hits" an expected item when the
paths are equal and the ranges overlap; an expected item with only a path matches any range
in that file. Resolving symbols to lines keeps the comparison fair for the `baseline`
strategy, whose fixed windows have no symbol names.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Span:
    path: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class Target:
    """One expected item, resolved to zero or more line ranges in one file."""

    path: str
    ranges: tuple[tuple[int, int], ...] = ()  # empty = whole file counts

    def matches(self, span: Span) -> bool:
        if span.path != self.path:
            return False
        if not self.ranges:
            return True
        return any(s <= span.end_line and span.start_line <= e for s, e in self.ranges)


def dedupe_spans(spans: Sequence[Span]) -> list[Span]:
    seen: dict[Span, None] = {}
    for s in spans:
        seen.setdefault(s, None)
    return list(seen)


def recall_at_k(retrieved: Sequence[Span], targets: Sequence[Target], k: int) -> float:
    if not targets:
        return 0.0
    top = retrieved[:k]
    found = sum(1 for t in targets if any(t.matches(s) for s in top))
    return found / len(targets)


def reciprocal_rank(retrieved: Sequence[Span], targets: Sequence[Target]) -> float:
    for rank, span in enumerate(retrieved, start=1):
        if any(t.matches(span) for t in targets):
            return 1.0 / rank
    return 0.0


def percentile(values: Sequence[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * p / 100
    lo, hi = math.floor(idx), math.ceil(idx)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo)


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0

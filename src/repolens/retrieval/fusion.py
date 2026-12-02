"""Reciprocal Rank Fusion (RRF): merge several ranked lists into one.

Why RRF: vector search returns cosine distances and keyword search returns text ranks. The
numbers are on different scales and can't be added, but *positions* can be compared. Each
chunk scores sum(1 / (k + rank)) over the lists it appears in (rank starts at 1). A chunk
ranked well by both searches beats one ranked well by only one. k=60 is the standard value
from the original RRF paper; it stops the very top ranks from dominating.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Fused:
    chunk_id: int
    score: float
    ranks: dict[str, int] = field(default_factory=dict)


def reciprocal_rank_fusion(ranked_lists: dict[str, list[int]], k: int = 60) -> list[Fused]:
    fused: dict[int, Fused] = {}
    for name, ids in ranked_lists.items():
        for rank, chunk_id in enumerate(ids, start=1):
            entry = fused.setdefault(chunk_id, Fused(chunk_id, 0.0))
            entry.score += 1.0 / (k + rank)
            entry.ranks[name] = rank
    # Ties broken by best single rank, then id, so results are deterministic.
    return sorted(
        fused.values(),
        key=lambda f: (-f.score, min(f.ranks.values()), f.chunk_id),
    )

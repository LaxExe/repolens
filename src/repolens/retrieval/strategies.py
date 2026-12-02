"""Named retrieval recipes. Each one adds exactly one idea to the previous one, so the eval
can measure what every technique is worth (an "ablation study").

    baseline       fixed 60-line windows, vector search only
    ast            tree-sitter chunks,    vector search only
    hybrid         tree-sitter chunks,    vector + keyword search, fused with RRF
    hybrid_rerank  hybrid + a cross-encoder reranker   (the default)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Strategy:
    name: str
    chunker: Literal["ast", "fixed"]
    use_vector: bool
    use_keyword: bool
    use_rerank: bool


STRATEGIES: dict[str, Strategy] = {
    "baseline": Strategy("baseline", "fixed", True, False, False),
    "ast": Strategy("ast", "ast", True, False, False),
    "hybrid": Strategy("hybrid", "ast", True, True, False),
    "hybrid_rerank": Strategy("hybrid_rerank", "ast", True, True, True),
}


def get_strategy(name: str) -> Strategy:
    try:
        return STRATEGIES[name]
    except KeyError:
        raise ValueError(
            f"Unknown strategy {name!r}; choose from {', '.join(STRATEGIES)}"
        ) from None

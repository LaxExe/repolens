"""Token-to-dollar math."""

from __future__ import annotations

import pytest

from repolens.models import Usage
from repolens.observability.costs import embedding_cost, llm_cost, total_cost


def test_llm_cost() -> None:
    usage = Usage(input_tokens=1_000_000, output_tokens=100_000, cache_read_tokens=1_000_000,
                  cache_write_tokens=1_000_000)  # fmt: skip
    # 4.00 input + 2.00 output + 0.20 cache read + 5.00 cache write
    assert llm_cost(usage, "claude-opus-5-5") == pytest.approx(11.20)
    assert llm_cost(usage, "unknown-model") == 0.0


def test_total_cost() -> None:
    usage = Usage(input_tokens=10_000, output_tokens=1_000, embed_tokens=1_000_000,
                  rerank_tokens=1_000_000)  # fmt: skip
    expected = (10_000 * 4 + 1_000 * 20) / 1e6 + 0.18 + 0.05
    assert total_cost(usage, "claude-opus-5-5", "voyage-code-3", "rerank-2.5") == pytest.approx(
        expected
    )
    assert embedding_cost(0, "voyage-code-3") == 0

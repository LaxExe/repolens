"""Prices and the token -> dollars calculation.

Prices are USD per million tokens. They change: check the providers' pricing pages and
update PRICES_CHECKED when you do.
  - Anthropic: https://docs.claude.com/en/docs/about-claude/pricing
  - Voyage AI: https://docs.voyageai.com/docs/pricing
  - Google Gemini: https://ai.google.dev/gemini-api/docs/pricing

Checked 2026-12-02:
  - Claude Opus 5.5 $4 / $20, cache read $0.20; Opus 5 $5 / $25; Sonnet 5.5 $2 / $10, cache
    read $0.10; Haiku 5.5 $0.10 / $0.50 (prompts up to 100K tokens). 5-minute cache writes
    cost 1.25x input. Source: Anthropic's model and pricing reference.
  - Voyage rerank-2.5 $0.05 and rerank-2.5-lite $0.02 per million tokens (official page).
    voyage-code-3 $0.18 per million from third-party listings; the official table did not
    show it when checked. Voyage gives each account free tokens (200M for voyage-code-3),
    which these estimates ignore, so real bills start lower.
  - Gemini (paid tier, standard): gemini-3.1-flash-lite $0.25 / $1.50, cache read $0.025;
    gemini-3.5-flash-lite $0.30 / $2.50, cache read $0.03; gemini-2.5-flash-lite $0.10 /
    $0.40. gemini-embedding-2 $0.20 and gemini-embedding-001 $0.15 per million input
    tokens. The free tier costs nothing (within its rate limits); these estimates assume
    paid usage. Gemini's implicit caching has no write charge.
"""

from __future__ import annotations

from dataclasses import dataclass

from repolens.models import Usage

PRICES_CHECKED = "2026-12-02"


@dataclass(frozen=True)
class LLMPrice:
    input: float
    output: float
    cache_read: float
    cache_write: float  # 5-minute cache writes cost 1.25x the input price


def _llm(input_price: float, output_price: float, cache_read: float) -> LLMPrice:
    return LLMPrice(input_price, output_price, cache_read, input_price * 1.25)


LLM_PRICES: dict[str, LLMPrice] = {
    "claude-opus-5-5": _llm(4.00, 20.00, 0.20),
    "claude-opus-5": _llm(5.00, 25.00, 0.50),
    "claude-sonnet-5-5": _llm(2.00, 10.00, 0.10),
    "claude-haiku-5-5": _llm(0.10, 0.50, 0.01),
    # Gemini: thinking tokens are billed as output; implicit caching has no write charge.
    "gemini-3.1-flash-lite": LLMPrice(0.25, 1.50, 0.025, 0.25),
    "gemini-3.5-flash-lite": LLMPrice(0.30, 2.50, 0.03, 0.30),
    "gemini-2.5-flash-lite": LLMPrice(0.10, 0.40, 0.01, 0.10),
}

EMBEDDING_PRICES: dict[str, float] = {
    "voyage-code-3": 0.18,
    "gemini-embedding-2": 0.20,
    "gemini-embedding-001": 0.15,
    "fake": 0.0,
}

RERANK_PRICES: dict[str, float] = {
    "rerank-2.5": 0.05,
    "rerank-2.5-lite": 0.02,
    "fake": 0.0,
}


def llm_cost(usage: Usage, model: str) -> float:
    price = LLM_PRICES.get(model)
    if price is None:
        return 0.0
    return (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_read_tokens * price.cache_read
        + usage.cache_write_tokens * price.cache_write
    ) / 1_000_000


def embedding_cost(tokens: int, model: str) -> float:
    return tokens * EMBEDDING_PRICES.get(model, 0.0) / 1_000_000


def rerank_cost(tokens: int, model: str) -> float:
    return tokens * RERANK_PRICES.get(model, 0.0) / 1_000_000


def total_cost(usage: Usage, llm_model: str, embedding_model: str, rerank_model: str) -> float:
    return (
        llm_cost(usage, llm_model)
        + embedding_cost(usage.embed_tokens, embedding_model)
        + rerank_cost(usage.rerank_tokens, rerank_model)
    )

"""All runtime settings for RepoLens, read from environment variables (or a `.env` file).

Why one Settings object: every model name, limit and budget lives in one typed place, so
behaviour can be changed without touching code, and tests can override settings cleanly.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- required for real use (tests use fakes and don't need keys) ---
    database_url: str = "postgresql://repolens:repolens@localhost:5432/repolens"
    gemini_api_key: str | None = None  # env GEMINI_API_KEY (the default provider)
    anthropic_api_key: str | None = None  # only for LLM_PROVIDER=anthropic
    voyage_api_key: str | None = None  # only for the voyage embedder or reranker

    # --- optional ---
    github_token: str | None = None

    # --- models ---
    # Defaults are Google's cheapest current models: gemini-3.1-flash-lite for answers and
    # gemini-embedding-2 for vectors. Set LLM_PROVIDER=anthropic and LLM_MODEL=claude-... to
    # use Claude instead.
    llm_provider: Literal["gemini", "anthropic"] = "gemini"
    llm_model: str = "gemini-3.1-flash-lite"
    llm_effort_rag: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    llm_effort_agent: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    judge_model: str = "gemini-3.1-flash-lite"
    embedding_provider: Literal["gemini", "voyage", "local", "fake"] = "gemini"
    embedding_model: str = "gemini-embedding-2"
    # Changing the dimension means re-creating the tables: `repolens db init --reset`.
    embedding_dim: int = 768
    local_embedding_model: str = "jinaai/jina-embeddings-v2-base-code"
    rerank_provider: Literal["voyage", "local", "none", "fake"] = "none"
    rerank_model: str = "rerank-2.5"
    local_rerank_model: str = "BAAI/bge-reranker-base"

    # --- retrieval ---
    # "hybrid" because the default setup has no reranker (RERANK_PROVIDER=none).
    default_strategy: str = "hybrid"
    candidates_per_retriever: int = 40
    rerank_input: int = 40
    final_top_k: int = 8
    context_token_budget: int = 14000

    # --- agent ---
    agent_max_steps: int = 12
    agent_max_input_tokens: int = 300_000

    # --- limits ---
    max_repo_size_mb: int = 200
    max_files: int = 5000
    max_file_bytes: int = 300_000
    max_chunks: int = 40_000
    clone_timeout_seconds: int = 180
    work_dir: Path = Path("/tmp/repolens")

    # --- web / abuse protection ---
    rate_limit_ask_per_hour: int = 30
    rate_limit_index_per_hour: int = 5
    daily_budget_usd: float = 5.00
    trust_proxy: bool = False
    # Salt for hashing client IPs in logs and rate limits. Empty = random per process.
    ip_hash_salt: str = ""


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings (cached). Tests call `get_settings.cache_clear()`."""
    return Settings()


def require(value: str | None, env_name: str) -> str:
    """Fail with a clear message when a required secret is missing."""
    if not value:
        raise RuntimeError(
            f"Missing {env_name}. Set it in your environment or in .env (see .env.example)."
        )
    return value

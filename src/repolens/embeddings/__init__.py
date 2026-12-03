"""Embedders turn text into vectors. `get_embedder()` picks one from settings."""

from __future__ import annotations

from functools import cache

from repolens.config import get_settings
from repolens.embeddings.base import Embedder, EmbedResult

__all__ = ["EmbedResult", "Embedder", "get_embedder"]


@cache
def get_embedder() -> Embedder:
    settings = get_settings()
    if settings.embedding_provider == "fake":
        from repolens.embeddings.fake import FakeEmbedder

        return FakeEmbedder(dim=settings.embedding_dim)
    if settings.embedding_provider == "local":
        from repolens.embeddings.local import LocalEmbedder

        return LocalEmbedder(settings.local_embedding_model)
    if settings.embedding_provider == "gemini":
        from repolens.embeddings.gemini import GeminiEmbedder

        return GeminiEmbedder(settings.embedding_model, settings.embedding_dim)
    from repolens.embeddings.voyage import VoyageEmbedder

    return VoyageEmbedder(settings.embedding_model, settings.embedding_dim)

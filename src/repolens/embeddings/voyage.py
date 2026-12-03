"""Embeddings from Voyage AI's code-specific model (voyage-code-3 by default)."""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence

import voyageai

from repolens.config import get_settings, require
from repolens.embeddings.base import EmbedResult
from repolens.ingest.fixed_chunker import estimate_tokens

log = logging.getLogger(__name__)

MAX_TEXTS_PER_BATCH = 128
MAX_TOKENS_PER_BATCH = 80_000  # under the API's per-request limit, with headroom


def batches(
    texts: Sequence[str],
    max_texts: int = MAX_TEXTS_PER_BATCH,
    max_tokens: int = MAX_TOKENS_PER_BATCH,
) -> Iterator[list[str]]:
    """Group texts so each request stays under both the count and token limits."""
    batch: list[str] = []
    tokens = 0
    for text in texts:
        t = estimate_tokens(text)
        if batch and (len(batch) >= max_texts or tokens + t > max_tokens):
            yield batch
            batch, tokens = [], 0
        batch.append(text)
        tokens += t
    if batch:
        yield batch


class VoyageEmbedder:
    def __init__(self, model: str, dim: int) -> None:
        self.model = model
        self.dim = dim
        api_key = require(get_settings().voyage_api_key, "VOYAGE_API_KEY")
        # The client retries rate limits and server errors with backoff.
        self._client = voyageai.Client(api_key=api_key, max_retries=3)

    def _embed(self, texts: Sequence[str], input_type: str) -> EmbedResult:
        vectors: list[list[float]] = []
        tokens = 0
        for batch in batches(texts):
            # Why input_type: Voyage prepends a different instruction for queries vs.
            # documents, which improves question -> code matching.
            result = self._client.embed(
                batch,
                model=self.model,
                input_type=input_type,
                truncation=True,
                output_dimension=self.dim,
            )
            vectors.extend([list(map(float, v)) for v in result.embeddings])
            tokens += int(result.total_tokens)
        return EmbedResult(vectors=vectors, tokens=tokens)

    def embed_documents(self, texts: Sequence[str]) -> EmbedResult:
        return self._embed(texts, "document")

    def embed_query(self, text: str) -> EmbedResult:
        return self._embed([text], "query")

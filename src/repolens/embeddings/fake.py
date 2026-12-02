"""A deterministic, offline embedder for tests.

Each word (identifiers split into parts) is hashed into one of `dim` buckets and the vector
is L2-normalised, so texts that share words end up close together. It needs no network and
costs nothing, which lets the whole pipeline run in tests.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence

from repolens.embeddings.base import EmbedResult
from repolens.ingest.fixed_chunker import estimate_tokens
from repolens.retrieval.tokenize import STOPWORDS, words


class FakeEmbedder:
    def __init__(self, dim: int = 64) -> None:
        self.model = "fake"
        self.dim = dim

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for w in words(text):
            if w in STOPWORDS:
                continue
            bucket = int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim
            vec[bucket] += 1.0
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0:
            vec[0] = 1.0
            return vec
        return [v / norm for v in vec]

    def embed_documents(self, texts: Sequence[str]) -> EmbedResult:
        return EmbedResult([self._vector(t) for t in texts], sum(map(estimate_tokens, texts)))

    def embed_query(self, text: str) -> EmbedResult:
        return self.embed_documents([text])

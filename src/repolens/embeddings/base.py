"""The interface every embedder implements, so providers are interchangeable."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass
class EmbedResult:
    vectors: list[list[float]]
    tokens: int


class Embedder(Protocol):
    """Turns text into vectors. Documents and queries may be embedded differently."""

    model: str
    dim: int

    def embed_documents(self, texts: Sequence[str]) -> EmbedResult: ...

    def embed_query(self, text: str) -> EmbedResult: ...

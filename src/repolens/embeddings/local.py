"""Optional: run an open-source embedding model locally (no API key).

Install with `uv sync --extra local`. Set EMBEDDING_PROVIDER=local and EMBEDDING_DIM to the
model's dimension (768 for the default jina-embeddings-v2-base-code).
"""

from __future__ import annotations

from collections.abc import Sequence

from repolens.embeddings.base import EmbedResult
from repolens.ingest.fixed_chunker import estimate_tokens


class LocalEmbedder:
    def __init__(self, model: str) -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise RuntimeError(
                "Local embeddings need the optional extra: uv sync --extra local"
            ) from exc
        self.model = model
        self._model = SentenceTransformer(model, trust_remote_code=True)
        self.dim = int(self._model.get_sentence_embedding_dimension() or 0)

    def embed_documents(self, texts: Sequence[str]) -> EmbedResult:
        vectors = self._model.encode(list(texts), normalize_embeddings=True, batch_size=32)
        return EmbedResult([list(map(float, v)) for v in vectors], sum(map(estimate_tokens, texts)))

    def embed_query(self, text: str) -> EmbedResult:
        return self.embed_documents([text])

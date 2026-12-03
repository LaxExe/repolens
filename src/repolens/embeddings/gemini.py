"""Embeddings from Google's Gemini API (gemini-embedding-2 by default, 768 dimensions).

gemini-embedding-2 has no task-type setting; Google's docs ask for a text prefix instead,
which tells the model whether it is reading a search query or a document:
  query:    "task: code retrieval | query: <question>"
  document: "title: none | text: <chunk>"
The older gemini-embedding-001 uses `task_type` (CODE_RETRIEVAL_QUERY / RETRIEVAL_DOCUMENT).

Vectors are L2-normalised here, because smaller-than-full dimensions are not always
normalised by the API, and cosine search assumes unit vectors.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from google import genai
from google.genai import errors, types

from repolens.config import get_settings, require
from repolens.embeddings.base import EmbedResult
from repolens.embeddings.voyage import batches
from repolens.generation.gemini_llm import RETRY
from repolens.ingest.fixed_chunker import estimate_tokens

MAX_TEXTS_PER_BATCH = 100  # the API's limit on texts per embedding request
MAX_TOKENS_PER_BATCH = 60_000


def normalize(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [float(v) / norm for v in vector]


class GeminiEmbedder:
    def __init__(self, model: str, dim: int) -> None:
        self.model = model
        self.dim = dim
        api_key = require(get_settings().gemini_api_key, "GEMINI_API_KEY")
        self._client = genai.Client(
            api_key=api_key, http_options=types.HttpOptions(retry_options=RETRY)
        )
        self._prefixed = not model.startswith("gemini-embedding-001")

    def _embed(self, texts: Sequence[str], query: bool) -> EmbedResult:
        if self._prefixed:
            fmt = "task: code retrieval | query: {}" if query else "title: none | text: {}"
            texts = [fmt.format(t) for t in texts]
            task_type = None
        else:
            task_type = "CODE_RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT"

        vectors: list[list[float]] = []
        tokens = 0
        for batch in batches(texts, MAX_TEXTS_PER_BATCH, MAX_TOKENS_PER_BATCH):
            try:
                result = self._client.models.embed_content(
                    model=self.model,
                    contents=batch,  # type: ignore[arg-type]
                    config=types.EmbedContentConfig(
                        task_type=task_type, output_dimensionality=self.dim
                    ),
                )
            except errors.APIError as exc:
                raise RuntimeError(f"Gemini embedding request failed: {exc}") from exc
            for emb in result.embeddings or []:
                vectors.append(normalize(emb.values or []))
            # The Gemini API doesn't report token counts for embeddings, so estimate them
            # for cost tracking.
            tokens += sum(estimate_tokens(t) for t in batch)
        if len(vectors) != len(texts):
            raise RuntimeError(f"Expected {len(texts)} embeddings, got {len(vectors)}.")
        return EmbedResult(vectors=vectors, tokens=tokens)

    def embed_documents(self, texts: Sequence[str]) -> EmbedResult:
        return self._embed(texts, query=False)

    def embed_query(self, text: str) -> EmbedResult:
        return self._embed([text], query=True)

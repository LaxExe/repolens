"""Shared data shapes passed between modules.

Why dataclasses instead of dicts: they document exactly which fields exist, give type
checking, and make it obvious what each pipeline stage produces and consumes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RepoRef:
    """A GitHub repository identity (owner + name), validated by `ingest.github`."""

    owner: str
    name: str

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def https_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.name}"


@dataclass(frozen=True)
class FileRecord:
    """One indexable text file from a repository (path is POSIX, relative to the root)."""

    path: str
    language: str | None
    size_bytes: int
    line_count: int
    content: str


@dataclass(frozen=True)
class Chunk:
    """A searchable piece of a file, produced by a chunker.

    Line numbers are 1-based and inclusive. `content` is the raw code; `embed_text` is the
    code plus a contextual header and is what gets embedded and reranked.
    """

    path: str
    language: str | None
    kind: str
    symbol_name: str | None
    parent_symbol: str | None
    signature: str | None
    start_line: int
    end_line: int
    content: str
    embed_text: str
    chunker: str

    @property
    def qualified_name(self) -> str | None:
        if not self.symbol_name:
            return None
        return (
            f"{self.parent_symbol}.{self.symbol_name}" if self.parent_symbol else self.symbol_name
        )


@dataclass
class RetrievedChunk:
    """A chunk returned by retrieval, with its final score and its rank at each stage."""

    chunk_id: int
    path: str
    start_line: int
    end_line: int
    symbol_name: str | None
    parent_symbol: str | None
    kind: str
    content: str
    embed_text: str
    score: float = 0.0
    ranks: dict[str, int] = field(default_factory=dict)

    @property
    def label(self) -> str:
        name = (
            f"{self.parent_symbol}.{self.symbol_name}" if self.parent_symbol else self.symbol_name
        )
        return name or self.kind


@dataclass(frozen=True)
class EvidenceRange:
    """A line range of a file that the model was actually shown (used to validate citations)."""

    path: str
    start_line: int
    end_line: int


@dataclass
class Citation:
    """A `[path:start-end]` reference found in an answer, after validation."""

    path: str
    start_line: int
    end_line: int
    valid: bool = False
    url: str | None = None
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "valid": self.valid,
            "url": self.url,
            "reason": self.reason,
        }


@dataclass
class Usage:
    """Token counts for one question (summed across every API call it made)."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    embed_tokens: int = 0
    rerank_tokens: int = 0

    def __iadd__(self, other: Usage) -> Usage:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.cache_write_tokens += other.cache_write_tokens
        self.embed_tokens += other.embed_tokens
        self.rerank_tokens += other.rerank_tokens
        return self

    @property
    def total_input_tokens(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens


@dataclass
class Answer:
    """The final result of a question, in either RAG or agent mode."""

    text: str
    html: str
    citations: list[Citation]
    usage: Usage
    cost_usd: float
    stage_ms: dict[str, int]
    retrieved: list[RetrievedChunk] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    status: str = "ok"
    model: str | None = None
    query_id: int | None = None

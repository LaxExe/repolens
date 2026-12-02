"""Turn retrieved chunks into the code-excerpt block of the prompt, within a token budget.

Each chunk is shown with line numbers so the model can cite exact ranges:

    <chunk id="1" path="app/auth.py" lines="10-42" symbol="AuthService.login">
      10 | def login(self, username, password):
      ...
    </chunk>

Chunks are kept in relevance order for the budget, but printed grouped by file so related
code sits together. A chunk is never cut in half: if it doesn't fit, smaller ones are tried.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from html import escape

from repolens.ingest.fixed_chunker import estimate_tokens
from repolens.models import EvidenceRange, RetrievedChunk


@dataclass
class ContextResult:
    text: str
    included: list[RetrievedChunk]
    tokens: int

    @property
    def evidence(self) -> list[EvidenceRange]:
        return [EvidenceRange(c.path, c.start_line, c.end_line) for c in self.included]


def number_lines(content: str, start_line: int) -> str:
    lines = content.split("\n")
    width = len(str(start_line + len(lines) - 1))
    return "\n".join(f"{n:>{width}} | {line}" for n, line in enumerate(lines, start=start_line))


def format_chunk(index: int, chunk: RetrievedChunk) -> str:
    symbol = f' symbol="{escape(chunk.label)}"' if chunk.symbol_name else ""
    return (
        f'<chunk id="{index}" path="{escape(chunk.path)}" '
        f'lines="{chunk.start_line}-{chunk.end_line}"{symbol}>\n'
        f"{number_lines(chunk.content, chunk.start_line)}\n</chunk>"
    )


def build_context(chunks: Sequence[RetrievedChunk], budget_tokens: int) -> ContextResult:
    included: list[RetrievedChunk] = []
    used = 0
    for chunk in chunks:  # relevance order decides what fits
        cost = estimate_tokens(format_chunk(0, chunk))
        if used + cost > budget_tokens:
            continue
        included.append(chunk)
        used += cost

    # Print grouped by file (files ordered by their best chunk), lines ascending within a file.
    file_order: dict[str, int] = {}
    for c in included:
        file_order.setdefault(c.path, len(file_order))
    ordered = sorted(included, key=lambda c: (file_order[c.path], c.start_line))
    text = "\n\n".join(format_chunk(i, c) for i, c in enumerate(ordered, start=1))
    return ContextResult(text=text, included=ordered, tokens=used)

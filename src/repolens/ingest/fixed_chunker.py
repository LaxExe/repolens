"""The simple chunker: fixed-size line windows (plus heading-based sections for Markdown).

It is used three ways:
1. as the `baseline` strategy in evals, to measure how much AST chunking helps;
2. as a fallback for languages tree-sitter chunking doesn't support;
3. for Markdown, where splitting on headings keeps each section together.

This module also owns `build_embed_text`, the contextual header shared by both chunkers.
"""

from __future__ import annotations

import re

from repolens.models import Chunk, FileRecord

WINDOW_LINES = 60
WINDOW_OVERLAP = 15
MAX_SECTION_LINES = 120

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*#*\s*$")


def estimate_tokens(text: str) -> int:
    """Rough token count: about 4 characters per token for English and code."""
    return max(1, len(text) // 4)


def build_embed_text(
    repo_slug: str,
    path: str,
    language: str | None,
    content: str,
    *,
    kind: str,
    symbol_name: str | None = None,
    parent_symbol: str | None = None,
    signature: str | None = None,
) -> str:
    """Prefix a chunk with where it lives.

    Why: a method body alone rarely says which file or class it belongs to. The header gives
    the embedding model and the reranker that context, which improves retrieval.
    """
    header = [f"# repo: {repo_slug}", f"# file: {path} ({language or 'text'})"]
    if symbol_name:
        qualified = f"{parent_symbol}.{symbol_name}" if parent_symbol else symbol_name
        header.append(f"# symbol: {qualified} ({kind})")
    if signature:
        header.append(f"# signature: {signature}")
    return "\n".join(header) + "\n" + content


def _lines(content: str) -> list[str]:
    lines = content.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def window_ranges(start: int, end: int, size: int, overlap: int) -> list[tuple[int, int]]:
    """Split [start, end] (1-based, inclusive) into overlapping windows."""
    if end - start + 1 <= size:
        return [(start, end)]
    ranges = []
    step = size - overlap
    s = start
    while True:
        e = min(s + size - 1, end)
        ranges.append((s, e))
        if e >= end:
            break
        s += step
    return ranges


def make_chunk(
    file: FileRecord,
    repo_slug: str,
    lines: list[str],
    start: int,
    end: int,
    *,
    kind: str,
    chunker: str,
    symbol_name: str | None = None,
    parent_symbol: str | None = None,
    signature: str | None = None,
) -> Chunk:
    content = "\n".join(lines[start - 1 : end])
    return Chunk(
        path=file.path,
        language=file.language,
        kind=kind,
        symbol_name=symbol_name,
        parent_symbol=parent_symbol,
        signature=signature,
        start_line=start,
        end_line=end,
        content=content,
        embed_text=build_embed_text(
            repo_slug,
            file.path,
            file.language,
            content,
            kind=kind,
            symbol_name=symbol_name,
            parent_symbol=parent_symbol,
            signature=signature,
        ),
        chunker=chunker,
    )


def _markdown_sections(lines: list[str]) -> list[tuple[int, int, str | None]]:
    """(start, end, heading) for each section; headings inside ``` fences are ignored."""
    starts: list[tuple[int, str | None]] = [(1, None)]
    in_fence = False
    for i, line in enumerate(lines, start=1):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence and (m := _HEADING_RE.match(line)) and i > 1:
            starts.append((i, m.group(2)))
        elif not in_fence and i == 1 and (m := _HEADING_RE.match(line)):
            starts[0] = (1, m.group(2))
    sections = []
    for idx, (s, heading) in enumerate(starts):
        e = starts[idx + 1][0] - 1 if idx + 1 < len(starts) else len(lines)
        if e >= s:
            sections.append((s, e, heading))
    return sections


def chunk_file(file: FileRecord, repo_slug: str, chunker: str = "fixed") -> list[Chunk]:
    """Chunk a file into windows (or Markdown sections)."""
    lines = _lines(file.content)
    if not lines:
        return []
    chunks: list[Chunk] = []

    if file.language == "markdown":
        for s, e, heading in _markdown_sections(lines):
            if not any(line.strip() for line in lines[s - 1 : e]):
                continue
            for ws, we in window_ranges(s, e, MAX_SECTION_LINES, WINDOW_OVERLAP):
                chunks.append(
                    make_chunk(
                        file, repo_slug, lines, ws, we,
                        kind="section", chunker=chunker, symbol_name=heading,
                    )
                )  # fmt: skip
        return chunks

    for s, e in window_ranges(1, len(lines), WINDOW_LINES, WINDOW_OVERLAP):
        if any(line.strip() for line in lines[s - 1 : e]):
            chunks.append(make_chunk(file, repo_slug, lines, s, e, kind="window", chunker=chunker))
    return chunks

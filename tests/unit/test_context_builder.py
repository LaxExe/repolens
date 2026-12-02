"""The context respects the token budget and never cuts a chunk in half."""

from __future__ import annotations

from repolens.generation.context_builder import build_context, format_chunk, number_lines
from repolens.models import RetrievedChunk


def _chunk(cid: int, path: str, start: int, n_lines: int) -> RetrievedChunk:
    content = "\n".join(f"line {i}" for i in range(n_lines))
    return RetrievedChunk(cid, path, start, start + n_lines - 1, f"f{cid}", None, "function",
                          content, content)  # fmt: skip


def test_number_lines() -> None:
    assert number_lines("a\nb", 9) == " 9 | a\n10 | b"


def test_budget_and_grouping() -> None:
    chunks = [
        _chunk(1, "b.py", 50, 10),
        _chunk(2, "a.py", 1, 400),  # too big for the budget: skipped
        _chunk(3, "b.py", 1, 10),
        _chunk(4, "c.py", 5, 10),
    ]
    result = build_context(chunks, budget_tokens=200)
    assert [c.chunk_id for c in result.included] == [3, 1, 4]  # b.py grouped, lines ascending
    assert result.tokens <= 200
    assert '<chunk id="1" path="b.py" lines="1-10" symbol="f3">' in result.text
    assert [e.path for e in result.evidence] == ["b.py", "b.py", "c.py"]


def test_format_chunk_escapes_attributes() -> None:
    chunk = _chunk(1, 'we"ird.py', 1, 1)
    assert 'path="we&quot;ird.py"' in format_chunk(1, chunk)

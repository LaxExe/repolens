"""Fixed windows overlap correctly; Markdown splits by heading."""

from __future__ import annotations

import itertools

from repolens.ingest.fixed_chunker import (
    WINDOW_LINES,
    WINDOW_OVERLAP,
    chunk_file,
    estimate_tokens,
    window_ranges,
)
from repolens.models import FileRecord


def test_window_ranges() -> None:
    assert window_ranges(1, 10, 60, 15) == [(1, 10)]
    assert window_ranges(1, 100, 60, 15) == [(1, 60), (46, 100)]
    ranges = window_ranges(1, 200, 60, 15)
    assert ranges[0] == (1, 60) and ranges[-1][1] == 200
    for (_, e1), (s2, _) in itertools.pairwise(ranges):
        assert e1 - s2 + 1 == 15  # overlap


def test_code_windows() -> None:
    text = "\n".join(f"x{i} = {i}" for i in range(130)) + "\n"
    chunks = chunk_file(FileRecord("a.py", "python", len(text), 130, text), "a/b")
    assert [c.kind for c in chunks] == ["window"] * 3
    assert chunks[0].start_line == 1 and chunks[0].end_line == WINDOW_LINES
    assert chunks[1].start_line == WINDOW_LINES - WINDOW_OVERLAP + 1
    assert all(c.chunker == "fixed" for c in chunks)


def test_markdown_sections_ignore_fenced_headings() -> None:
    text = "# Title\nintro\n## Install\nrun it\n```bash\n# not a heading\n```\n## Usage\nuse it\n"
    chunks = chunk_file(FileRecord("README.md", "markdown", len(text), 9, text), "a/b")
    assert [c.symbol_name for c in chunks] == ["Title", "Install", "Usage"]
    assert chunks[1].start_line == 3 and chunks[1].end_line == 7


def test_estimate_tokens() -> None:
    assert estimate_tokens("abcd" * 10) == 10
    assert estimate_tokens("") == 1

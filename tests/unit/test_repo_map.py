"""The repo map lists the tree, key definitions and the README start."""

from __future__ import annotations

from pathlib import Path

from repolens.ingest.ast_chunker import chunk_file
from repolens.ingest.file_filter import iter_indexable_files
from repolens.ingest.repo_map import MAX_CHARS, build_repo_map

SAMPLE = Path(__file__).parents[1] / "fixtures" / "sample_repo"


def test_repo_map() -> None:
    files = list(iter_indexable_files(SAMPLE))
    chunks = [c for f in files for c in chunk_file(f, "acme/sample")]
    text = build_repo_map("acme/sample", files, chunks)
    assert "app/" in text and "server.js" in text
    assert "app/auth.py: require_login(), get_profile(), Token, AuthService" in text
    assert "# Sample App" in text
    assert len(text) <= MAX_CHARS

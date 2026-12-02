"""File filtering skips junk, binaries, symlinks and likely secrets."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from repolens.config import get_settings
from repolens.ingest.file_filter import TooManyFiles, iter_indexable_files


def _write(root: Path, rel: str, content: str | bytes) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content)


def test_filters(tmp_path: Path) -> None:
    _write(tmp_path, "src/app.py", "def main():\n    return 1\n")
    _write(tmp_path, "README.md", "# Hello\n")
    _write(tmp_path, "node_modules/lib/index.js", "module.exports = 1\n")
    _write(tmp_path, "package-lock.json", "{}\n")
    _write(tmp_path, ".env", "SECRET=1\n")
    _write(tmp_path, "certs/server.pem", "-----BEGIN-----\n")
    _write(tmp_path, "logo.png", b"\x89PNG\x00\x00")
    _write(tmp_path, "data.bin.py", b"abc\x00def")
    _write(tmp_path, "dist/bundle.js", "x")
    _write(tmp_path, "static/app.min.js", "x")
    _write(tmp_path, "weird.xyz", "data")
    _write(tmp_path, "big.py", "x = 1\n" * 100_000)
    _write(tmp_path, "latin1.py", "caf\xe9".encode("latin-1"))
    _write(tmp_path, ".github/workflows/ci.yml", "on: push\n")
    os.symlink(tmp_path / "src/app.py", tmp_path / "link.py")

    files = {f.path: f for f in iter_indexable_files(tmp_path)}
    assert set(files) == {"src/app.py", "README.md", ".github/workflows/ci.yml"}
    app = files["src/app.py"]
    assert app.language == "python" and app.line_count == 2


def test_too_many_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "max_files", 3)
    for i in range(5):
        _write(tmp_path, f"f{i}.py", "x = 1\n")
    with pytest.raises(TooManyFiles):
        list(iter_indexable_files(tmp_path))

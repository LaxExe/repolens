"""Decide which files in a cloned repository are worth indexing.

We keep real source code and docs, and skip everything that would add noise or risk:
dependencies, build output, lockfiles, minified bundles, binaries, huge files, symlinks
and anything that looks like a secret.
"""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Iterator
from pathlib import Path

from repolens.config import get_settings
from repolens.ingest.languages import detect_language
from repolens.models import FileRecord

SKIP_DIRS = {
    ".git",
    "node_modules",
    "vendor",
    "third_party",
    "dist",
    "build",
    "out",
    "target",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".next",
    ".nuxt",
    "coverage",
    "site-packages",
    "bower_components",
    ".idea",
    ".vscode",
}

SKIP_FILE_PATTERNS = [
    # lockfiles and generated files
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "uv.lock",
    "Cargo.lock",
    "go.sum",
    "composer.lock",
    "Gemfile.lock",
    "Pipfile.lock",
    "*.min.js",
    "*.min.css",
    "*.map",
    "*.pb.go",
    "*_pb2.py",
    "*_pb2_grpc.py",
    "*.snap",
    # likely secrets
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "id_rsa*",
    "id_ed25519*",
    "*.p12",
    "*.pfx",
    "credentials*.json",
    "*.keystore",
]

BINARY_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".bmp", ".svg", ".pdf", ".zip",
    ".gz", ".tar", ".tgz", ".bz2", ".xz", ".7z", ".jar", ".class", ".so", ".dylib", ".dll",
    ".exe", ".bin", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".mp3", ".mp4", ".mov",
    ".wav", ".pyc", ".o", ".a", ".db", ".sqlite", ".parquet", ".pkl", ".npy", ".onnx",
}  # fmt: skip


class TooManyFiles(ValueError):
    pass


def should_skip_name(name: str) -> bool:
    return any(fnmatch.fnmatch(name, pattern) for pattern in SKIP_FILE_PATTERNS)


def looks_minified(text: str) -> bool:
    lines = text.splitlines() or [""]
    return len(text) > 2000 and len(text) / len(lines) > 300


def read_text_file(path: Path, max_bytes: int) -> str | None:
    """Return the file's text, or None if it is too big, binary or not UTF-8."""
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size > max_bytes or size == 0:
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in raw[:8192]:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return text.replace("\r\n", "\n")


def iter_indexable_files(root: Path) -> Iterator[FileRecord]:
    """Walk `root` and yield every file worth indexing, with POSIX paths relative to root."""
    settings = get_settings()
    count = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        # Prune skipped and hidden directories in place so os.walk doesn't descend into them.
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in SKIP_DIRS
            and not (d.startswith(".") and d not in {".github"})
            and not os.path.islink(os.path.join(dirpath, d))
        )
        for filename in sorted(filenames):
            full = Path(dirpath) / filename
            if full.is_symlink() or should_skip_name(filename):
                continue
            if full.suffix.lower() in BINARY_SUFFIXES:
                continue
            rel = full.relative_to(root).as_posix()
            language = detect_language(rel)
            if language is None and (full.suffix or filename.startswith(".")):
                continue  # unknown extension or tool dotfile: almost always data or config
            text = read_text_file(full, settings.max_file_bytes)
            if text is None or looks_minified(text):
                continue
            count += 1
            if count > settings.max_files:
                raise TooManyFiles(f"Repository has more than {settings.max_files} indexable files")
            yield FileRecord(
                path=rel,
                language=language,
                size_bytes=len(text.encode("utf-8")),
                line_count=text.count("\n") + (0 if text.endswith("\n") else 1),
                content=text,
            )

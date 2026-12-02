"""AST chunking produces complete, named units with exact line ranges."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

from repolens.ingest.ast_chunker import MAX_CHUNK_LINES, chunk_file
from repolens.ingest.languages import detect_language
from repolens.models import FileRecord

SAMPLE = Path(__file__).parents[1] / "fixtures" / "sample_repo"


def _record(rel: str) -> FileRecord:
    text = (SAMPLE / rel).read_text()
    return FileRecord(rel, detect_language(rel), len(text), text.count("\n") + 1, text)


def _by_name(chunks):
    return {(c.parent_symbol, c.symbol_name): c for c in chunks if c.symbol_name}


def test_python_definitions() -> None:
    chunks = chunk_file(_record("app/auth.py"), "acme/sample")
    named = _by_name(chunks)

    decorated = named[(None, "get_profile")]
    assert decorated.kind == "function"
    assert decorated.content.startswith("@require_login")  # decorator stays with the function

    assert named[(None, "Token")].kind == "class"  # small class: one chunk

    header = named[(None, "AuthService")]  # large class: header + methods
    assert header.kind == "class_header"
    login = named[("AuthService", "login")]
    assert login.kind == "method"
    assert login.signature == "def login(self, username: str, password: str) -> Token:"
    assert "# symbol: AuthService.login (method)" in login.embed_text
    assert "# file: app/auth.py (python)" in login.embed_text

    module = [c for c in chunks if c.kind == "module"]
    assert module and "import hashlib" in module[0].content


def test_content_matches_line_ranges() -> None:
    for rel in ["app/auth.py", "app/db.py", "web/server.js", "README.md"]:
        record = _record(rel)
        lines = record.content.split("\n")
        for c in chunk_file(record, "acme/sample"):
            assert c.content == "\n".join(lines[c.start_line - 1 : c.end_line])
            assert 1 <= c.start_line <= c.end_line <= len(lines)


def test_no_overlaps_between_definitions() -> None:
    chunks = sorted(chunk_file(_record("app/auth.py"), "acme/sample"), key=lambda c: c.start_line)
    for a, b in itertools.pairwise(chunks):
        assert a.end_line < b.start_line


def test_javascript() -> None:
    named = _by_name(chunk_file(_record("web/server.js"), "acme/sample"))
    assert named[(None, "handleRequest")].kind == "function"  # export const f = async () => {}
    assert named[(None, "Router")].kind == "class"
    assert named[(None, "startServer")].kind == "function"


def test_oversized_function_is_windowed_with_signature() -> None:
    body = "\n".join(f"    x{i} = {i}" for i in range(300))
    text = f"def huge():\n{body}\n    return 1\n"
    chunks = chunk_file(FileRecord("big.py", "python", len(text), 302, text), "acme/sample")
    parts = [c for c in chunks if c.symbol_name == "huge"]
    assert len(parts) >= 3
    assert all(c.end_line - c.start_line + 1 <= MAX_CHUNK_LINES for c in parts)
    assert all("# signature: def huge():" in c.embed_text for c in parts)


@pytest.mark.parametrize(
    ("path", "language", "text", "name"),
    [
        ("main.go", "go", "package m\n\nfunc (s *S) Serve() error {\n\treturn nil\n}\n", "Serve"),
        ("A.java", "java", "class A {\n  void run() {}\n}\n", "A"),
        ("lib.rs", "rust", "fn parse(x: u8) -> u8 {\n    x\n}\n", "parse"),
        ("x.ts", "typescript", "export interface User {\n  id: string\n}\n", "User"),
    ],
)
def test_other_languages(path: str, language: str, text: str, name: str) -> None:
    chunks = chunk_file(FileRecord(path, language, len(text), text.count("\n"), text), "a/b")
    assert name in {c.symbol_name for c in chunks}


def test_unsupported_language_falls_back_to_windows() -> None:
    text = "\n".join(f"line {i}" for i in range(100))
    chunks = chunk_file(FileRecord("notes.txt", "text", len(text), 100, text), "a/b")
    assert {c.kind for c in chunks} == {"window"}
    assert all(c.chunker == "ast" for c in chunks)


def test_javascript_function_assignments() -> None:
    text = (
        "var app = exports = module.exports = {};\n"
        "\n"
        "app.handle = function handle(req, res) {\n"
        "  return res.end();\n"
        "};\n"
        "\n"
        "exports.compile = function (val) {\n"
        "  return val;\n"
        "};\n"
        "\n"
        "View.prototype.lookup = function lookup(name) {\n"
        "  return name;\n"
        "};\n"
        "\n"
        "handler = () => 1;\n"
        "app.port = 3000;\n"
    )
    record = FileRecord("lib/app.js", "javascript", len(text), text.count("\n") + 1, text)
    named = _by_name(chunk_file(record, "acme/sample"))

    assert (named[("app", "handle")].start_line, named[("app", "handle")].end_line) == (3, 5)
    assert ("exports", "compile") in named
    assert ("View.prototype", "lookup") in named
    assert (None, "handler") in named
    # Assigning a non-function value is not a definition.
    assert ("app", "port") not in named

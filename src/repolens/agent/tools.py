"""The agent's read-only tools, backed by Postgres (the clone is gone after indexing).

Each tool has two halves:
- a JSON schema (what Claude sees: name, description, parameters), with `strict: true` so
  the arguments always match the schema. Every field is required; "use the default" is
  expressed with sentinel values (e.g. end_line = 0 means "to the end of the file").
- an implementation that returns compact plain text plus the line ranges it showed
  (the "evidence" that citations are later validated against).

Every tool is bounded (lines, matches, files scanned, pattern length) so one call can't
flood the context or hang the server, and paths can never escape the repository.
"""

from __future__ import annotations

import posixpath
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import regex

from repolens.db import queries
from repolens.db.connection import connection
from repolens.models import EvidenceRange
from repolens.retrieval.retriever import retrieve

MAX_READ_LINES = 250
SEARCH_PREVIEW_LINES = 12
MAX_SEARCH_K = 15
MAX_SYMBOLS = 20
MAX_GREP_MATCHES = 50
MAX_GREP_FILES = 2000
MAX_GREP_LINE_CHARS = 1000
MAX_PATTERN_CHARS = 200
MAX_LIST_ENTRIES = 200


@dataclass
class ToolResult:
    text: str
    evidence: list[EvidenceRange] = field(default_factory=list)
    is_error: bool = False
    usage_embed_tokens: int = 0
    usage_rerank_tokens: int = 0


class ToolError(ValueError):
    """A bad tool call (unknown path, invalid input). Reported to the model, not raised."""


def _schema(name: str, description: str, properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


TOOLS: list[dict[str, Any]] = [
    _schema(
        "search_code",
        "Semantic + keyword search over the repository's functions, classes and docs. Use it "
        "first to find where a concept lives when you don't know the file. Returns locations "
        "with a short preview of each match.",
        {
            "query": {"type": "string", "description": "What to look for, in plain words."},
            "k": {"type": "integer", "description": "Number of results, 1-15 (use 8)."},
        },
    ),
    _schema(
        "read_file",
        f"Read lines of a file, with line numbers. At most {MAX_READ_LINES} lines per call; "
        "the header says how many lines the file has so you can page through it.",
        {
            "path": {"type": "string", "description": "File path relative to the repo root."},
            "start_line": {"type": "integer", "description": "First line (1-based). Use 1."},
            "end_line": {
                "type": "integer",
                "description": f"Last line, inclusive. Use 0 to read {MAX_READ_LINES} lines.",
            },
        },
    ),
    _schema(
        "list_directory",
        "List the files and folders directly inside a directory, with line counts.",
        {"path": {"type": "string", "description": 'Directory path; "" for the repo root.'}},
    ),
    _schema(
        "find_symbol",
        "Find where a function, method or class is defined, by name (exact matches first, "
        "then prefix matches). Like 'go to definition'.",
        {"name": {"type": "string", "description": "Symbol name, e.g. send or Session."}},
    ),
    _schema(
        "grep_code",
        "Find exact text across files (error messages, config keys, call sites). Literal "
        f"match unless regex is true. Returns up to {MAX_GREP_MATCHES} matching lines.",
        {
            "pattern": {"type": "string", "description": "Text (or regex) to find."},
            "path_prefix": {
                "type": "string",
                "description": 'Only search files under this path; "" for everywhere.',
            },
            "regex": {"type": "boolean", "description": "Treat pattern as a regex."},
        },
    ),
]


def normalize_path(path: str, allow_root: bool = False) -> str:
    """Make a repo-relative POSIX path, refusing anything that could escape the repo."""
    path = (path or "").strip().replace("\\", "/")
    if path in {"", ".", "/"}:
        if allow_root:
            return ""
        raise ToolError("A file path is required.")
    if path.startswith("/") or path.startswith("~") or re.match(r"^[A-Za-z]:", path):
        raise ToolError("Use a path relative to the repository root.")
    if ".." in path.split("/"):
        raise ToolError("Paths may not contain '..'.")
    norm = posixpath.normpath(path)
    return "" if norm == "." else norm


def _int(value: Any, name: str, lo: int, hi: int, default: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    if n < lo:
        return default if n == 0 else lo
    return min(n, hi)


def numbered(lines: list[str], start: int) -> str:
    width = len(str(start + len(lines) - 1))
    return "\n".join(f"{n:>{width}} | {line}" for n, line in enumerate(lines, start=start))


class RepoTools:
    """Tool implementations bound to one indexed repository."""

    def __init__(self, repo: queries.RepoRow) -> None:
        self.repo = repo
        self._handlers: dict[str, Callable[[dict[str, Any]], ToolResult]] = {
            "search_code": self.search_code,
            "read_file": self.read_file,
            "list_directory": self.list_directory,
            "find_symbol": self.find_symbol,
            "grep_code": self.grep_code,
        }

    def run(self, name: str, args: dict[str, Any]) -> ToolResult:
        handler = self._handlers.get(name)
        if handler is None:
            return ToolResult(f"Unknown tool {name!r}.", is_error=True)
        if not isinstance(args, dict):
            return ToolResult("Tool input must be an object.", is_error=True)
        try:
            return handler(args)
        except ToolError as exc:
            return ToolResult(f"Error: {exc}", is_error=True)

    # -- tools -------------------------------------------------------------

    def search_code(self, args: dict[str, Any]) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            raise ToolError("query must not be empty.")
        k = _int(args.get("k"), "k", 1, MAX_SEARCH_K, 8)
        result = retrieve(self.repo.id, query, "hybrid_rerank", top_k=k)
        if not result.chunks:
            return ToolResult("No matches.")
        blocks, evidence = [], []
        for c in result.chunks:
            preview = c.content.split("\n")[:SEARCH_PREVIEW_LINES]
            end = c.start_line + len(preview) - 1
            more = "" if end >= c.end_line else f"\n   … ({c.end_line - end} more lines)"
            blocks.append(
                f"{c.path}:{c.start_line}-{c.end_line}  {c.label} ({c.kind})\n"
                f"{numbered(preview, c.start_line)}{more}"
            )
            evidence.append(EvidenceRange(c.path, c.start_line, end))
        return ToolResult(
            "\n\n".join(blocks),
            evidence,
            usage_embed_tokens=result.usage.embed_tokens,
            usage_rerank_tokens=result.usage.rerank_tokens,
        )

    def read_file(self, args: dict[str, Any]) -> ToolResult:
        path = normalize_path(str(args.get("path", "")))
        with connection() as conn:
            f = queries.get_file(conn, self.repo.id, path)
        if f is None:
            raise ToolError(f"No indexed file at {path!r}. Try list_directory or find_symbol.")
        lines = f.content.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        total = len(lines)
        start = _int(args.get("start_line"), "start_line", 1, max(total, 1), 1)
        end_arg = _int(args.get("end_line"), "end_line", 0, 10**9, 0)
        end = start + MAX_READ_LINES - 1 if end_arg == 0 else end_arg
        end = min(end, start + MAX_READ_LINES - 1, total)
        if total == 0:
            return ToolResult(f"{path} is empty.")
        header = f"{path} (lines {start}-{end} of {total})"
        if end < total:
            header += f"; call again with start_line={end + 1} for more"
        return ToolResult(
            header + "\n" + numbered(lines[start - 1 : end], start),
            [EvidenceRange(path, start, end)],
        )

    def list_directory(self, args: dict[str, Any]) -> ToolResult:
        path = normalize_path(str(args.get("path", "")), allow_root=True)
        prefix = f"{path}/" if path else ""
        with connection() as conn:
            files = queries.list_files(conn, self.repo.id)
        dirs: dict[str, int] = {}
        entries: list[str] = []
        for file_path, line_count in files:
            if not file_path.startswith(prefix):
                continue
            rest = file_path[len(prefix) :]
            if "/" in rest:
                d = rest.split("/", 1)[0]
                dirs[d] = dirs.get(d, 0) + 1
            else:
                entries.append(f"[file] {rest} ({line_count} lines)")
        if not dirs and not entries:
            raise ToolError(f"No indexed directory at {path!r}.")
        lines = [f"[dir]  {d}/ ({n} files)" for d, n in sorted(dirs.items())] + entries
        shown = lines[:MAX_LIST_ENTRIES]
        extra = len(lines) - len(shown)
        text = f"{path or '(repo root)'}:\n" + "\n".join(shown)
        if extra:
            text += f"\n… and {extra} more"
        return ToolResult(text)

    def find_symbol(self, args: dict[str, Any]) -> ToolResult:
        name = str(args.get("name", "")).strip().split(".")[-1]
        if not name:
            raise ToolError("name must not be empty.")
        with connection() as conn:
            rows = queries.find_symbols(conn, self.repo.id, name, MAX_SYMBOLS)
        if not rows:
            return ToolResult(f"No definitions named {name!r}. Try search_code or grep_code.")
        lines, evidence = [], []
        for r in rows:
            qualified = (
                f"{r['parent_symbol']}.{r['symbol_name']}"
                if r["parent_symbol"]
                else r["symbol_name"]
            )
            lines.append(
                f"{r['path']}:{r['start_line']}-{r['end_line']}  {qualified} ({r['kind']})\n"
                f"    {r['start_line']} | {r['signature'] or ''}"
            )
            evidence.append(EvidenceRange(r["path"], r["start_line"], r["start_line"]))
        return ToolResult("\n".join(lines), evidence)

    def grep_code(self, args: dict[str, Any]) -> ToolResult:
        pattern = str(args.get("pattern", ""))
        if not pattern.strip():
            raise ToolError("pattern must not be empty.")
        if len(pattern) > MAX_PATTERN_CHARS:
            raise ToolError(f"pattern is longer than {MAX_PATTERN_CHARS} characters.")
        prefix = normalize_path(str(args.get("path_prefix", "")), allow_root=True)
        use_regex = bool(args.get("regex", False))
        deadline = time.monotonic() + 3.0  # total time limit for the whole search
        if use_regex:
            try:
                compiled = regex.compile(pattern)
            except regex.error as exc:
                raise ToolError(f"Invalid regex: {exc}") from exc

            def matcher(line: str) -> bool:
                # Why the timeout: a pattern like (a+)+$ can take exponential time on one
                # line; the `regex` module can abort a single match, `re` cannot.
                remaining = max(0.01, deadline - time.monotonic())
                return compiled.search(line, timeout=remaining) is not None
        else:

            def matcher(line: str) -> bool:
                return pattern in line

        with connection() as conn:
            files = queries.iter_file_contents(conn, self.repo.id, prefix, MAX_GREP_FILES)
        matches, evidence = [], []
        timed_out = False
        for path, content in files:
            for n, line in enumerate(content.split("\n"), start=1):
                if len(line) > MAX_GREP_LINE_CHARS:
                    continue
                try:
                    hit = matcher(line)
                except TimeoutError:
                    timed_out = True
                    break
                if hit:
                    matches.append(f"{path}:{n}: {line.strip()[:200]}")
                    evidence.append(EvidenceRange(path, n, n))
                    if len(matches) >= MAX_GREP_MATCHES:
                        break
            if timed_out or len(matches) >= MAX_GREP_MATCHES or time.monotonic() > deadline:
                timed_out = timed_out or time.monotonic() > deadline
                break
        if not matches:
            note = " (search stopped at the time limit)" if timed_out else ""
            return ToolResult(f"No matches for {pattern!r}{note}.")
        text = "\n".join(matches)
        if len(matches) >= MAX_GREP_MATCHES:
            text += f"\n… stopped at {MAX_GREP_MATCHES} matches; narrow with path_prefix"
        elif timed_out:
            text += "\n… search stopped early (time limit); narrow the pattern or path_prefix"
        return ToolResult(text, evidence)


def summarize_call(name: str, args: dict[str, Any]) -> str:
    """A short human-readable line for the UI's live step list."""
    if name == "search_code":
        return f"🔍 search_code: {args.get('query', '')!r}"
    if name == "read_file":
        end = args.get("end_line") or "…"
        return f"📄 read_file: {args.get('path', '')} {args.get('start_line', 1)}–{end}"
    if name == "list_directory":
        return f"📁 list_directory: {args.get('path') or '/'}"
    if name == "find_symbol":
        return f"🎯 find_symbol: {args.get('name', '')}"
    if name == "grep_code":
        return f"🔎 grep_code: {args.get('pattern', '')!r}"
    return name

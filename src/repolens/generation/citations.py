"""Citations: find `[path:start-end]` references in an answer, check them, and link them.

A citation is *valid* only if the file exists, the range is real, and the lines overlap
code the model was actually shown (RAG: the included chunks; agent: what its tools
returned). This is checked by code, not trusted: models can produce plausible-looking but
wrong references. Valid citations become GitHub permalinks pinned to the indexed commit.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from html import escape

from markdown_it import MarkdownIt

from repolens.models import Citation, EvidenceRange

# A bracket group that is not a markdown link ("[text](url)").
_BRACKET_RE = re.compile(r"\[([^\[\]\n]{3,400})\](?!\()")
# One citation inside a bracket group: optional backticks around the path.
_ITEM_RE = re.compile(r"^\s*`?([^\s`:\[\]]+?)`?\s*:\s*L?(\d+)(?:\s*[-–]\s*L?(\d+))?\s*$")


@dataclass(frozen=True)
class ParsedCitation:
    path: str
    start_line: int
    end_line: int


def _parse_group(inner: str) -> list[ParsedCitation] | None:
    """All items in a bracket group, or None if any item isn't a citation."""
    items = [p for p in re.split(r"[;,]\s*(?=`?[^\s`:]+:)", inner) if p.strip()]
    parsed = []
    for item in items:
        m = _ITEM_RE.match(item)
        if not m:
            return None
        path = m.group(1).removeprefix("./")
        start = int(m.group(2))
        end = int(m.group(3) or m.group(2))
        parsed.append(ParsedCitation(path, start, end))
    return parsed or None


def parse_citations(text: str) -> list[ParsedCitation]:
    """Every distinct citation in order of first appearance."""
    seen: dict[ParsedCitation, None] = {}
    for match in _BRACKET_RE.finditer(text):
        for c in _parse_group(match.group(1)) or []:
            seen.setdefault(c, None)
    return list(seen)


def github_url(owner: str, name: str, sha: str, path: str, start: int, end: int) -> str:
    anchor = f"#L{start}" if start == end else f"#L{start}-L{end}"
    return f"https://github.com/{owner}/{name}/blob/{sha}/{path}{anchor}"


def validate(
    parsed: Sequence[ParsedCitation],
    evidence: Sequence[EvidenceRange],
    file_line_counts: dict[str, int],
    *,
    owner: str,
    name: str,
    sha: str,
) -> list[Citation]:
    citations = []
    for p in parsed:
        c = Citation(p.path, p.start_line, p.end_line)
        line_count = file_line_counts.get(p.path)
        if line_count is None:
            c.reason = "unknown_file"
        elif p.start_line < 1 or p.end_line < p.start_line or p.start_line > line_count:
            c.reason = "bad_range"
        elif not any(
            e.path == p.path and e.start_line <= p.end_line and p.start_line <= e.end_line
            for e in evidence
        ):
            c.reason = "not_in_evidence"
        else:
            c.valid = True
            c.url = github_url(owner, name, sha, p.path, p.start_line, min(p.end_line, line_count))
        citations.append(c)
    return citations


_md = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table")


def _citation_html(c: Citation | None, label: str) -> str:
    text = escape(label)
    if c is not None and c.valid and c.url:
        return f'<a class="cite" href="{escape(c.url)}" target="_blank" rel="noopener">{text}</a>'
    reason = escape(c.reason if c is not None and c.reason else "unverified")
    return f'<span class="cite invalid" title="Not verified: {reason}">{text}</span>'


def render_answer_html(text: str, citations: Sequence[Citation]) -> str:
    """Markdown -> safe HTML (raw HTML disabled), with citations turned into links.

    Citations are swapped for placeholder tokens before rendering so markdown can't mangle
    them, then the tokens are replaced with the link markup.
    """
    by_key = {(c.path, c.start_line, c.end_line): c for c in citations}
    replacements: dict[str, str] = {}

    def swap(match: re.Match[str]) -> str:
        group = _parse_group(match.group(1))
        if not group:
            return match.group(0)
        parts = []
        for p in group:
            token = f"RLCITE{len(replacements)}X"
            label = f"{p.path}:{p.start_line}" + (
                f"-{p.end_line}" if p.end_line != p.start_line else ""
            )
            replacements[token] = _citation_html(
                by_key.get((p.path, p.start_line, p.end_line)), label
            )
            parts.append(token)
        return "[" + ", ".join(parts) + "]"

    html = _md.render(_BRACKET_RE.sub(swap, text))
    for token, markup in replacements.items():
        html = html.replace(token, markup)
    return html

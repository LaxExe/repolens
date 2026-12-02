"""Code-aware word handling for keyword (full-text) search.

Problem: Postgres' text search does not know that `getUserById` contains the words
"get", "user", "by" and "id", but people ask questions in plain words. So for both the
indexed chunks and the questions we emit every identifier twice: as one joined word
(`getuserbyid`) and as its parts (`get user by id`). Exact-name questions match the joined
form; natural-language questions match the parts.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from repolens.models import Chunk

_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_\-]*|\d+")
_PART_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
MAX_BODY_CHARS = 100_000

STOPWORDS: frozenset[str] = frozenset(
    """
    a about above after again against all am an and any are as at be because been before
    being below between both but by can could did do does doing done down during each few
    for from further had has have having he her here hers him his how i if in into is it
    its itself just me more most my no nor not now of off on once only or other our ours
    out over own same she should so some such than that the their theirs them then there
    these they this those through to too under until up very was we were what when where
    which while who whom why will with would you your yours yourself explain show tell find
    give list describe happen happens happening work works working used use uses using get
    gets code codebase function functions method methods class classes file files repo
    repository implemented implementation implement defined define defines handle handled
    handles project app application thing things way ways part parts
    """.split()
)
# Words kept even though they look generic, because they matter in code questions.
_KEEP = frozenset({"get", "set", "id", "use"})
QUERY_STOPWORDS = STOPWORDS - _KEEP


def split_identifier(identifier: str) -> list[str]:
    """`getUserByID` -> ["get", "user", "by", "id"]; `HTTPServer` -> ["http", "server"]."""
    parts: list[str] = []
    for piece in re.split(r"[_\-]+", identifier):
        parts.extend(p.lower() for p in _PART_RE.findall(piece))
    return [p for p in parts if p]


def expand(identifier: str) -> list[str]:
    """The joined form plus the parts (if there is more than one part)."""
    parts = split_identifier(identifier)
    joined = "".join(parts)
    if not joined:
        return []
    return [joined, *parts] if len(parts) > 1 else [joined]


def words(text: str) -> Iterator[str]:
    """Every searchable word in `text`, identifiers expanded."""
    for match in _IDENT_RE.finditer(text):
        yield from expand(match.group(0))


def build_search_text(chunk: Chunk) -> tuple[str, str]:
    """(high-weight text, body text) for a chunk's tsvector.

    Path segments, the symbol, its parent class and the signature are "high weight": a
    match there means the chunk is *about* that word, not just mentioning it.
    """
    high_sources = [
        chunk.path.replace("/", " ").replace(".", " "),
        chunk.symbol_name or "",
        chunk.parent_symbol or "",
        chunk.signature or "",
    ]
    high = " ".join(w for src in high_sources for w in words(src))
    body = " ".join(words(chunk.content[:MAX_BODY_CHARS]))
    return high, body


def question_terms(question: str) -> list[str]:
    """Search terms for a question: expanded, stopwords removed, de-duplicated, safe."""
    seen: dict[str, None] = {}
    for w in words(question):
        if len(w) < 2 or w in QUERY_STOPWORDS or not re.fullmatch(r"[a-z0-9]+", w):
            continue
        seen.setdefault(w, None)
    return list(seen)


def to_tsquery(terms: list[str]) -> str:
    """OR the terms together: ranking (not filtering) decides what is most relevant."""
    return " | ".join(terms)

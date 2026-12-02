"""The smart chunker: split code at function, class and method boundaries using tree-sitter.

tree-sitter parses a file into a syntax tree (like a compiler does). We walk the top-level
nodes and emit one chunk per definition, so every chunk is a complete, named unit of code:

- function            -> one chunk (oversized ones become overlapping windows that keep the
                         signature in their header)
- small class         -> one chunk
- large class         -> a `class_header` chunk (class line, docstring, fields) plus one
                         `method` chunk per method, each knowing its parent class
- everything else     -> `module` chunks of contiguous leftover lines (imports, constants,
                         top-level statements)

Files in languages without an AstSpec, or that fail to parse, fall back to fixed windows.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import cache

from tree_sitter import Node, Parser
from tree_sitter_language_pack import get_parser

from repolens.ingest import fixed_chunker
from repolens.ingest.fixed_chunker import make_chunk, window_ranges
from repolens.ingest.languages import AST_LANGUAGES, AstSpec
from repolens.models import Chunk, FileRecord

log = logging.getLogger(__name__)

MAX_CHUNK_LINES = 120
MIN_CHUNK_LINES = 3
OVERSIZE_OVERLAP = 20
MAX_SIGNATURE_CHARS = 200


@dataclass
class _Def:
    start: int  # 1-based inclusive
    end: int
    kind: str
    name: str | None
    parent: str | None
    signature: str | None


@cache
def _parser(language: str) -> Parser:
    return get_parser(language)  # type: ignore[arg-type]


def _line_span(node: Node) -> tuple[int, int]:
    start = node.start_point.row + 1
    end_row = node.end_point.row
    # A node that ends at column 0 actually finished on the previous line.
    if node.end_point.column == 0 and end_row > node.start_point.row:
        end_row -= 1
    return start, end_row + 1


def _text(node: Node | None) -> str | None:
    if node is None or node.text is None:
        return None
    return node.text.decode("utf-8", errors="replace")


def _name_of(node: Node) -> str | None:
    name = node.child_by_field_name("name")
    if name is not None:
        return _text(name)
    if node.type == "impl_item":  # Rust: `impl Foo` / `impl Trait for Foo`
        trait, typ = node.child_by_field_name("trait"), node.child_by_field_name("type")
        if trait is not None and typ is not None:
            return f"{_text(trait)} for {_text(typ)}"
        return _text(typ)
    for child in node.named_children:  # Go: type_declaration -> type_spec(name)
        if child.type in {"type_spec", "type_alias"}:
            return _text(child.child_by_field_name("name"))
    return None


def _signature(node: Node, lines: list[str]) -> str:
    first = lines[node.start_point.row].strip() if node.start_point.row < len(lines) else ""
    return first[:MAX_SIGNATURE_CHARS]


def _unwrap(node: Node, spec: AstSpec) -> Node:
    """Return the definition inside a wrapper (decorator / export), or the node itself."""
    if node.type in spec.wrappers:
        inner = node.child_by_field_name("definition") or node.child_by_field_name("declaration")
        if inner is None:
            inner = next((c for c in node.named_children if c.type != "decorator"), None)
        if inner is not None:
            return inner
    return node


def _function_variable_name(node: Node, spec: AstSpec) -> str | None:
    """`const handler = async () => {}` is a function in all but name; detect it."""
    if node.type not in spec.function_variables:
        return None
    for declarator in node.named_children:
        if declarator.type != "variable_declarator":
            continue
        value = declarator.child_by_field_name("value")
        if value is not None and value.type in spec.function_values:
            return _text(declarator.child_by_field_name("name"))
    return None


def _assigned_function(node: Node, spec: AstSpec) -> tuple[str | None, str] | None:
    """`app.handle = function () {}` -> ("app", "handle"); `foo = () => {}` -> (None, "foo")."""
    if node.type not in spec.function_assignments:
        return None
    expr = node.named_children[0] if node.named_children else None
    if expr is None or expr.type != "assignment_expression":
        return None
    value = expr.child_by_field_name("right")
    # `exports = module.exports = function () {}`: follow the chain to the function.
    while value is not None and value.type == "assignment_expression":
        value = value.child_by_field_name("right")
    if value is None or value.type not in spec.function_values:
        return None
    left = expr.child_by_field_name("left")
    if left is None:
        return None
    if left.type == "member_expression":
        prop = _text(left.child_by_field_name("property"))
        if prop:
            return _text(left.child_by_field_name("object")), prop
        return None
    if left.type == "identifier" and (name := _text(left)):
        return None, name
    return None


def _methods_of(class_node: Node, spec: AstSpec) -> list[tuple[Node, Node]]:
    """(outer node incl. decorators, inner definition) for each method in a class body."""
    body = class_node.child_by_field_name("body")
    if body is None:
        body = next((c for c in class_node.named_children if "body" in c.type), None)
    if body is None:
        return []
    methods = []
    for child in body.named_children:
        inner = _unwrap(child, spec)
        if inner.type in spec.methods:
            methods.append((child, inner))
    return methods


def _collect_defs(root: Node, spec: AstSpec, lines: list[str]) -> list[_Def]:
    defs: list[_Def] = []
    for outer in root.named_children:
        inner = _unwrap(outer, spec)
        start, end = _line_span(outer)
        name = _name_of(inner)
        signature = _signature(inner, lines)

        if inner.type in spec.classes:
            methods = _methods_of(inner, spec)
            if end - start + 1 <= MAX_CHUNK_LINES or not methods:
                defs.append(_Def(start, end, "class", name, None, signature))
                continue
            first_method_start = _line_span(methods[0][0])[0]
            header_end = max(start, min(first_method_start - 1, start + MAX_CHUNK_LINES - 1))
            defs.append(_Def(start, header_end, "class_header", name, None, signature))
            for m_outer, m_inner in methods:
                ms, me = _line_span(m_outer)
                defs.append(
                    _Def(ms, me, "method", _name_of(m_inner), name, _signature(m_inner, lines))
                )
        elif inner.type in spec.functions:
            defs.append(_Def(start, end, "function", name, None, signature))
        elif (var_name := _function_variable_name(inner, spec)) is not None:
            defs.append(_Def(start, end, "function", var_name, None, signature))
        elif (assigned := _assigned_function(inner, spec)) is not None:
            owner, fn_name = assigned
            defs.append(_Def(start, end, "function", fn_name, owner, signature))
    return defs


def _leftover_blocks(covered: list[bool], lines: list[str]) -> list[tuple[int, int]]:
    """Contiguous runs of lines not covered by any definition, trimmed of blank edges."""
    blocks: list[tuple[int, int]] = []
    i = 1
    n = len(lines)
    while i <= n:
        if covered[i] or not lines[i - 1].strip():
            i += 1
            continue
        j = i
        while j + 1 <= n and not covered[j + 1]:
            j += 1
        while j > i and not lines[j - 1].strip():
            j -= 1
        blocks.append((i, j))
        i = j + 1
    return blocks


def chunk_file(file: FileRecord, repo_slug: str) -> list[Chunk]:
    """Chunk one file at definition boundaries (falls back to fixed windows)."""
    spec = AST_LANGUAGES.get(file.language or "")
    if spec is None:
        return fixed_chunker.chunk_file(file, repo_slug, chunker="ast")
    try:
        tree = _parser(file.language or "").parse(file.content.encode("utf-8"))
    except Exception:
        log.warning("tree-sitter failed on %s; using fixed windows", file.path)
        return fixed_chunker.chunk_file(file, repo_slug, chunker="ast")

    lines = file.content.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines:
        return []

    defs = _collect_defs(tree.root_node, spec, lines)
    chunks: list[Chunk] = []
    covered = [False] * (len(lines) + 2)

    for d in defs:
        end = min(d.end, len(lines))
        for ln in range(d.start, end + 1):
            covered[ln] = True
        for ws, we in window_ranges(d.start, end, MAX_CHUNK_LINES, OVERSIZE_OVERLAP):
            chunks.append(
                make_chunk(
                    file,
                    repo_slug,
                    lines,
                    ws,
                    we,
                    kind=d.kind,
                    chunker="ast",
                    symbol_name=d.name,
                    parent_symbol=d.parent,
                    signature=d.signature,
                )
            )

    for idx, (s, e) in enumerate(_leftover_blocks(covered, lines)):
        non_blank = sum(1 for line in lines[s - 1 : e] if line.strip())
        # Keep the first block (usually imports: useful for "where is X used?") and any
        # block with real content; drop stray one-liners between definitions.
        if idx > 0 and non_blank < MIN_CHUNK_LINES:
            continue
        for ws, we in window_ranges(s, e, MAX_CHUNK_LINES, OVERSIZE_OVERLAP):
            chunks.append(make_chunk(file, repo_slug, lines, ws, we, kind="module", chunker="ast"))

    chunks.sort(key=lambda c: (c.start_line, c.end_line))
    return chunks

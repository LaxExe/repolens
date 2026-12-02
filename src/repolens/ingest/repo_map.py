"""Build a compact overview of a repository: its folder tree, key symbols and README start.

The repo map goes into every prompt so the model has a mental map of the project, even for
broad questions like "give me an overview" where no single chunk has the answer.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import PurePosixPath

from repolens.models import Chunk, FileRecord

MAX_DEPTH = 3
MAX_CHILDREN = 15
TOP_FILES = 40
MAX_SYMBOLS_PER_FILE = 8
README_LINES = 40
MAX_CHARS = 8000  # about 2,000 tokens


def _tree_lines(paths: Sequence[str]) -> list[str]:
    tree: dict[str, set[str]] = defaultdict(set)
    file_counts: Counter[str] = Counter()
    for path in paths:
        parts = PurePosixPath(path).parts
        for depth in range(len(parts)):
            parent = "/".join(parts[:depth])
            tree[parent].add("/".join(parts[: depth + 1]))
        for depth in range(len(parts)):
            file_counts["/".join(parts[:depth])] += 1
    is_dir = {p for p in tree if p}

    out: list[str] = []

    def walk(node: str, depth: int) -> None:
        children = sorted(tree.get(node, ()), key=lambda c: (c not in is_dir, c))
        if len(children) > MAX_CHILDREN and depth > 0:
            out.append("  " * depth + f"… ({file_counts[node]} files)")
            return
        for child in children:
            label = PurePosixPath(child).name
            if child in is_dir:
                if depth + 1 >= MAX_DEPTH:
                    out.append("  " * depth + f"{label}/ ({file_counts[child]} files)")
                else:
                    out.append("  " * depth + f"{label}/")
                    walk(child, depth + 1)
            else:
                out.append("  " * depth + label)

    walk("", 0)
    return out


def _central_files(chunks: Sequence[Chunk]) -> list[tuple[str, list[str]]]:
    symbols: dict[str, list[str]] = defaultdict(list)
    for c in chunks:
        if c.chunker != "ast" or not c.symbol_name or c.kind in {"section", "window"}:
            continue
        if c.kind == "method":
            continue  # keep the map to top-level names
        label = f"{c.symbol_name}()" if c.kind == "function" else c.symbol_name
        if label not in symbols[c.path]:
            symbols[c.path].append(label)

    def score(path: str) -> tuple[int, int]:
        depth = len(PurePosixPath(path).parts)
        is_test = any(p in {"test", "tests", "docs", "examples"} for p in PurePosixPath(path).parts)
        return (-(len(symbols[path]) - 3 * depth - (10 if is_test else 0)), depth)

    ranked = sorted(symbols, key=score)[:TOP_FILES]
    return [(p, symbols[p][:MAX_SYMBOLS_PER_FILE]) for p in sorted(ranked)]


def build_repo_map(repo_slug: str, files: Sequence[FileRecord], chunks: Sequence[Chunk]) -> str:
    parts = [f"Repository: {repo_slug} ({len(files)} indexed files)", "", "Tree:"]
    parts += _tree_lines([f.path for f in files])

    central = _central_files(chunks)
    if central:
        parts += ["", "Key definitions:"]
        for path, names in central:
            parts.append(f"{path}: {', '.join(names)}")

    readme = next(
        (f for f in files if PurePosixPath(f.path).name.lower().startswith("readme")
         and len(PurePosixPath(f.path).parts) == 1),
        None,
    )  # fmt: skip
    if readme:
        head = readme.content.splitlines()[:README_LINES]
        parts += ["", f"{readme.path} (first {len(head)} lines):", *head]

    text = "\n".join(parts)
    if len(text) > MAX_CHARS:
        text = text[: MAX_CHARS - 20].rsplit("\n", 1)[0] + "\n… (truncated)"
    return text

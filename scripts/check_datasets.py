"""Check that every expected location in the eval datasets exists at the pinned commit.

Usage: uv run python scripts/check_datasets.py <checkouts-dir>

<checkouts-dir> holds one checkout per dataset, named after the dataset file
(flask/, fastapi/, ...), each at the dataset's pinned commit. No database or API keys
needed: files are chunked in memory with the same AST chunker the index uses, and symbols
are matched the same way as `queries.definition_ranges`.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from repolens.evals.dataset import load_datasets
from repolens.ingest.ast_chunker import chunk_file
from repolens.ingest.file_filter import iter_indexable_files


def main(checkouts: Path) -> int:
    problems = 0
    for ds in load_datasets():
        root = checkouts / ds.name
        head = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
        if head != ds.commit:
            print(f"[{ds.name}] checkout is at {head or '?'}, dataset pins {ds.commit}")
            problems += 1
            continue
        files = {f.path: f for f in iter_indexable_files(root)}
        chunks = {}
        for q in ds.questions:
            for exp in q.expected:
                f = files.get(exp.path)
                if f is None:
                    print(f"[{ds.name}] {q.id}: {exp.path} is not an indexed file")
                    problems += 1
                    continue
                if exp.lines and not (1 <= exp.lines[0] <= exp.lines[1] <= f.line_count):
                    print(f"[{ds.name}] {q.id}: lines {exp.lines} outside {exp.path}")
                    problems += 1
                if exp.symbol:
                    if exp.path not in chunks:
                        chunks[exp.path] = chunk_file(f, "check/check")
                    parent, _, name = exp.symbol.rpartition(".")
                    found = [
                        c
                        for c in chunks[exp.path]
                        if c.symbol_name == name and (not parent or c.parent_symbol == parent)
                    ]
                    if not found:
                        print(f"[{ds.name}] {q.id}: {exp.symbol} not found in {exp.path}")
                        problems += 1
        print(f"[{ds.name}] {len(ds.questions)} questions checked")
    print("OK" if problems == 0 else f"{problems} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1])))

"""Run one indexing job end to end.

    URL -> validate -> GitHub metadata -> resolve commit -> cache check
        -> clone -> filter files -> chunk -> repo map -> embed -> store (one transaction)

The work is split into three functions so each caller uses only what it needs:
- `prepare_repo`       validates the URL and creates/finds the repos row (fast; used by the API)
- `index_repo`         clones and indexes an existing row (slow; used by the worker and CLI)
- `build_index_from_directory`  everything after the clone (used directly by tests)
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from pathlib import Path

from repolens.config import get_settings
from repolens.db import queries
from repolens.db.connection import connection
from repolens.embeddings import get_embedder
from repolens.ingest import ast_chunker, fixed_chunker
from repolens.ingest.file_filter import iter_indexable_files
from repolens.ingest.github import (
    fetch_metadata,
    parse_github_url,
    resolve_commit,
    temporary_clone,
)
from repolens.ingest.repo_map import build_repo_map
from repolens.models import Chunk, RepoRef
from repolens.observability.costs import embedding_cost
from repolens.retrieval.tokenize import build_search_text

log = logging.getLogger(__name__)

ProgressCallback = Callable[[str, int, int], None]
EMBED_BATCH = 128
VALID_CHUNKERS = ("ast", "fixed")


class TooManyChunks(ValueError):
    pass


def _noop(stage: str, done: int, total: int) -> None:
    pass


def prepare_repo(url: str, sha: str | None = None) -> queries.RepoRow:
    """Validate the URL, check GitHub, resolve the commit and return the repos row."""
    ref = parse_github_url(url)
    meta = fetch_metadata(ref)
    commit = resolve_commit(ref, sha)
    with connection() as conn:
        return queries.create_or_get_repo(
            conn,
            ref.owner,
            ref.name,
            commit,
            default_branch=meta.default_branch if meta else None,
            description=meta.description if meta else None,
        )


def needs_indexing(repo: queries.RepoRow, chunkers: Sequence[str]) -> bool:
    """Cache check: a ready repo that already has every requested chunker is reused."""
    return not (repo.status == "ready" and set(chunkers) <= set(repo.chunkers))


def chunk_files(files, repo_slug: str, chunkers: Sequence[str]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for chunker in chunkers:
        for f in files:
            if chunker == "ast":
                chunks.extend(ast_chunker.chunk_file(f, repo_slug))
            else:
                chunks.extend(fixed_chunker.chunk_file(f, repo_slug, chunker="fixed"))
    return chunks


def build_index_from_directory(
    repo: queries.RepoRow,
    root: Path,
    chunkers: Sequence[str],
    progress: ProgressCallback = _noop,
) -> None:
    """Filter, chunk, embed and store the checkout at `root` for an existing repos row."""
    settings = get_settings()
    for c in chunkers:
        if c not in VALID_CHUNKERS:
            raise ValueError(f"Unknown chunker {c!r}")

    progress("scanning", 0, 0)
    files = list(iter_indexable_files(root))
    if not files:
        raise ValueError("No indexable source files found")

    progress("chunking", 0, len(files))
    chunks = chunk_files(files, repo.slug, chunkers)
    if len(chunks) > settings.max_chunks:
        raise TooManyChunks(f"{len(chunks)} chunks exceeds the limit of {settings.max_chunks}")
    ast_chunks = [c for c in chunks if c.chunker == "ast"] or chunks
    repo_map = build_repo_map(repo.slug, files, ast_chunks)

    embedder = get_embedder()
    if embedder.dim != settings.embedding_dim:
        raise RuntimeError(
            f"Embedder dimension {embedder.dim} does not match EMBEDDING_DIM "
            f"{settings.embedding_dim}; fix the setting and re-run `repolens db init`."
        )
    vectors: list[list[float]] = []
    embed_tokens = 0
    for i in range(0, len(chunks), EMBED_BATCH):
        progress("embedding", i, len(chunks))
        batch = chunks[i : i + EMBED_BATCH]
        result = embedder.embed_documents([c.embed_text for c in batch])
        vectors.extend(result.vectors)
        embed_tokens += result.tokens
    progress("embedding", len(chunks), len(chunks))

    progress("storing", 0, len(chunks))
    search_texts = [build_search_text(c) for c in chunks]
    tokens = [fixed_chunker.estimate_tokens(c.content) for c in chunks]
    with connection() as conn:  # one transaction: readers never see a half-written index
        queries.replace_repo_content(conn, repo.id, files, chunks, vectors, search_texts, tokens)
        queries.mark_repo_ready(
            conn,
            repo.id,
            chunkers=list(chunkers),
            file_count=len(files),
            chunk_count=len(chunks),
            total_bytes=sum(f.size_bytes for f in files),
            repo_map=repo_map,
            embed_tokens=embed_tokens,
            index_cost_usd=embedding_cost(embed_tokens, embedder.model),
        )
    progress("done", len(chunks), len(chunks))
    log.info("Indexed %s: %d files, %d chunks", repo.slug, len(files), len(chunks))


def index_repo(
    repo: queries.RepoRow,
    chunkers: Sequence[str] = ("ast",),
    progress: ProgressCallback = _noop,
) -> queries.RepoRow:
    """Clone and index a repos row (no-op if it is already indexed with these chunkers)."""
    if not needs_indexing(repo, chunkers):
        return repo
    # Keep chunkers that were already indexed, so adding `fixed` doesn't drop `ast`.
    wanted = sorted(set(chunkers) | (set(repo.chunkers) if repo.status == "ready" else set()))
    with connection() as conn:
        queries.update_repo_status(conn, repo.id, "indexing")
    try:
        progress("cloning", 0, 0)
        with temporary_clone(RepoRef(repo.owner, repo.name), repo.commit_sha) as root:
            build_index_from_directory(repo, root, wanted, progress)
    except Exception as exc:
        with connection() as conn:
            queries.update_repo_status(conn, repo.id, "failed", str(exc)[:500])
        raise
    with connection() as conn:
        fresh = queries.get_repo(conn, repo.id)
    assert fresh is not None
    return fresh


def index_repository(
    url: str,
    sha: str | None = None,
    chunkers: Sequence[str] = ("ast",),
    progress: ProgressCallback = _noop,
) -> queries.RepoRow:
    """Convenience: prepare + index in one call (used by the CLI)."""
    return index_repo(prepare_repo(url, sha), chunkers, progress)

"""The `repolens` command-line interface.

Commands: db init, index, search, ask, eval, worker, serve, repos.
Each command is a thin layer over the library modules, so everything the web app can do
can also be done (and debugged) from the terminal.
"""

from __future__ import annotations

import logging

import typer
from rich.console import Console
from rich.table import Table

from repolens.db import queries
from repolens.db.connection import connection, init_db
from repolens.ingest.github import parse_github_url

app = typer.Typer(help="RepoLens: ask questions about any GitHub repo.", no_args_is_help=True)
db_app = typer.Typer(help="Database commands.", no_args_is_help=True)
app.add_typer(db_app, name="db")
console = Console()


def _setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@db_app.command("init")
def db_init() -> None:
    """Create the database extension, tables and indexes (safe to re-run)."""
    init_db()
    console.print("[green]Database initialised.[/green]")


@app.command("repos")
def repos(limit: int = typer.Option(50, help="How many to show.")) -> None:
    """List indexed repositories."""
    with connection() as conn:
        rows = queries.list_repos(conn, limit=limit)
    table = Table("id", "repo", "commit", "status", "files", "chunks", "chunkers", "indexed")
    for r in rows:
        table.add_row(
            str(r.id),
            r.slug,
            r.short_sha,
            r.status,
            str(r.file_count or "-"),
            str(r.chunk_count or "-"),
            ",".join(r.chunkers),
            r.indexed_at.strftime("%Y-%m-%d %H:%M") if r.indexed_at else "-",
        )
    console.print(table)


def resolve_repo(spec: str) -> queries.RepoRow:
    """Accept a numeric repo id, `owner/name` or a GitHub URL; return the latest ready index."""
    with connection() as conn:
        if spec.isdigit():
            repo = queries.get_repo(conn, int(spec))
        else:
            ref = parse_github_url(spec)
            repo = queries.find_latest_ready_repo(conn, ref.owner, ref.name)
    if repo is None or repo.status != "ready":
        console.print(f"[red]No ready index for {spec}. Run `repolens index {spec}` first.[/red]")
        raise typer.Exit(1)
    return repo


@app.command("index")
def index(
    url: str = typer.Argument(..., help="GitHub URL or owner/name."),
    commit: str | None = typer.Option(None, help="Index this exact 40-char commit SHA."),
    with_baseline: bool = typer.Option(
        False, "--with-baseline", help="Also build fixed-size chunks (needed for evals)."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Index a repository (instant if this commit is already indexed)."""
    from rich.progress import BarColumn, Progress, TextColumn, TimeElapsedColumn

    from repolens.ingest.pipeline import index_repo, needs_indexing, prepare_repo

    _setup_logging(verbose)
    chunkers = ["ast", "fixed"] if with_baseline else ["ast"]
    repo = prepare_repo(url, commit)
    if not needs_indexing(repo, chunkers):
        console.print(f"[green]Cache hit:[/green] {repo.slug}@{repo.short_sha} is already indexed.")
    else:
        with Progress(
            TextColumn("[bold]{task.description}"),
            BarColumn(),
            TextColumn("{task.completed}/{task.total}"),
            TimeElapsedColumn(),
            console=console,
        ) as bar:
            task = bar.add_task("cloning", total=None)

            def progress(stage: str, done: int, total: int) -> None:
                bar.update(task, description=stage, completed=done, total=total or None)

            repo = index_repo(repo, chunkers, progress)
    console.print(
        f"[bold]{repo.slug}@{repo.short_sha}[/bold] (id {repo.id}): {repo.file_count} files, "
        f"{repo.chunk_count} chunks, {repo.embed_tokens} embedding tokens, "
        f"${repo.index_cost_usd or 0:.4f}"
    )


@app.command("search")
def search(
    repo: str = typer.Argument(..., help="Repo id, owner/name or URL."),
    question: str = typer.Argument(...),
    strategy: str = typer.Option("hybrid_rerank", help="baseline | ast | hybrid | hybrid_rerank"),
    top_k: int = typer.Option(8, help="How many results."),
) -> None:
    """Show what retrieval returns for a question, with the rank from each stage."""
    from repolens.retrieval.retriever import retrieve

    row = resolve_repo(repo)
    result = retrieve(row.id, question, strategy, top_k=top_k)
    table = Table("#", "location", "symbol", "kind", "score", "vector", "keyword", "rerank")
    for i, c in enumerate(result.chunks, start=1):
        table.add_row(
            str(i),
            f"{c.path}:{c.start_line}-{c.end_line}",
            c.label,
            c.kind,
            f"{c.score:.3f}",
            *(str(c.ranks.get(k, "-")) for k in ("vector", "keyword", "rerank")),
        )
    console.print(table)
    console.print(f"stage ms: {result.stage_ms}")


@app.command("worker")
def worker(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    """Run the background indexing worker."""
    from repolens.worker import Worker

    _setup_logging(verbose)
    Worker().run_forever()


if __name__ == "__main__":
    app()

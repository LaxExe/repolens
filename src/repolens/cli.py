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


if __name__ == "__main__":
    app()

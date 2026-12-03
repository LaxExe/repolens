"""The `repolens` command-line interface.

Commands: db init, index, search, ask, eval, worker, serve, repos.
Each command is a thin layer over the library modules, so everything the web app can do
can also be done (and debugged) from the terminal.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from repolens.db import queries
from repolens.db.connection import SchemaMismatch, connection, init_db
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
def db_init(
    reset: bool = typer.Option(
        False, "--reset", help="Drop all RepoLens tables first (deletes indexed repos)."
    ),
) -> None:
    """Create the database extension, tables and indexes (safe to re-run)."""
    try:
        init_db(reset=reset)
    except SchemaMismatch as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from None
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
    strategy: str = typer.Option(
        "", help="baseline | ast | hybrid | hybrid_rerank (default: DEFAULT_STRATEGY)"
    ),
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


def print_answer_events(events) -> dict | None:
    """Stream (event, data) pairs from RAG or agent mode to the terminal."""
    done = None
    for event, data in events:
        if event == "stage":
            console.print(f"[dim]… {data['stage']}[/dim]")
        elif event == "tool":
            console.print(f"[cyan]  {data['summary']}[/cyan] [dim]({data['ms']} ms)[/dim]")
        elif event == "token":
            console.out(data["text"], end="", highlight=False)
        elif event == "error":
            console.print(f"\n[red]{data['message']}[/red]")
        elif event == "done":
            done = data
            console.print()
    return done


@app.command("ask")
def ask(
    repo: str = typer.Argument(..., help="Repo id, owner/name or URL."),
    question: str = typer.Argument(...),
    mode: str = typer.Option("rag", help="rag | agent"),
    strategy: str = typer.Option(
        "", help="Retrieval strategy for rag mode (default: DEFAULT_STRATEGY)."
    ),
    show_sources: bool = typer.Option(False, "--show-sources", help="List retrieved chunks."),
) -> None:
    """Ask a question and stream the answer with validated citations."""
    from repolens.generation.answerer import answer_rag

    row = resolve_repo(repo)
    if mode == "agent":
        from repolens.agent.runner import run_agent

        events = run_agent(row, question)
    else:
        events = answer_rag(row, question, strategy)

    sources: list[dict] = []

    def tap(stream):
        for event, data in stream:
            if event == "sources":
                sources.extend(data["chunks"])
            yield event, data

    done = print_answer_events(tap(events))
    if done is None:
        raise typer.Exit(1)
    if show_sources and sources:
        table = Table("#", "location", "symbol", "score", "ranks")
        for i, c in enumerate(sources, start=1):
            table.add_row(str(i), f"{c['path']}:{c['start_line']}-{c['end_line']}", c["symbol"],
                          f"{c['score']:.3f}", str(c["ranks"]))  # fmt: skip
        console.print(table)
    console.print("[bold]Citations[/bold]")
    for c in done["citations"]:
        mark = "[green]✓[/green]" if c["valid"] else f"[red]✗ {c['reason']}[/red]"
        console.print(f"  {mark} {c['path']}:{c['start_line']}-{c['end_line']}")
    console.print(
        f"[dim]{done['status']} · ${done['cost_usd']:.4f} · {done['total_ms']} ms · "
        f"model {done['model']} · stages {done['stage_ms']}[/dim]"
    )


@app.command("eval")
def eval_cmd(
    dataset: list[Path] | None = typer.Option(None, "--dataset", help="YAML dataset(s)."),
    strategies: str = typer.Option(
        "baseline,ast,hybrid,hybrid_rerank,agent", help="Comma-separated strategies."
    ),
    limit: int | None = typer.Option(None, help="Only the first N questions per dataset."),
    no_judge: bool = typer.Option(False, "--no-judge", help="Skip the LLM judge."),
    retrieval_only: bool = typer.Option(
        False, "--retrieval-only", help="Retrieval metrics only: no LLM calls, no cost."
    ),
    no_cache: bool = typer.Option(False, "--no-cache", help="Ignore cached results."),
    workers: int = typer.Option(4, help="Parallel questions."),
    yes: bool = typer.Option(False, "--yes", help="Run even if the estimate is over $2."),
) -> None:
    """Run the evaluation suite and write a report to evals/results/."""
    from repolens.evals.dataset import load_datasets
    from repolens.evals.report import write_report
    from repolens.evals.runner import estimate_cost, run_eval

    _setup_logging()
    datasets = load_datasets(dataset)
    names = [s.strip() for s in strategies.split(",") if s.strip()]
    n = sum(min(len(d.questions), limit or 10**9) for d in datasets)
    estimate = estimate_cost(n, names, not no_judge, retrieval_only)
    console.print(f"{n} questions × {len(names)} strategies · estimated cost ${estimate:.2f}")
    if estimate > 2 and not yes:
        console.print("[yellow]Estimate is over $2. Re-run with --yes to proceed.[/yellow]")
        raise typer.Exit(1)

    done = 0

    def on_result(r) -> None:
        nonlocal done
        done += 1
        verdict = "" if r.passed is None else (" pass" if r.passed else " fail")
        console.print(
            f"[dim]{done:>4}[/dim] {r.question_id:<14} {r.strategy:<14} R@5={r.recall_5:.2f}"
            f"{verdict} {r.status}"
        )

    run = run_eval(
        datasets,
        names,
        limit=limit,
        judge_answers=not no_judge,
        retrieval_only=retrieval_only,
        workers=workers,
        use_cache=not no_cache,
        on_result=on_result,
    )
    path = write_report(run)
    console.print(path.read_text().split("## By question category")[0])
    console.print(f"[green]Report written to {path}[/green]")


@app.command("eval-calibrate")
def eval_calibrate(
    results: Path = typer.Argument(..., help="A results.json from `repolens eval`."),
    sample: int = typer.Option(20, help="How many judged answers to hand-grade."),
    score: bool = typer.Option(False, "--score", help="Score a filled-in calibration file."),
) -> None:
    """Check the LLM judge against your own grading.

    First run writes judge_calibration.yaml next to results.json with N judged answers and
    an empty `human_verdict` for each. Fill those in (pass/fail), then run with --score.
    """
    import random

    import yaml

    out = results.parent / "judge_calibration.yaml"
    if score:
        items = yaml.safe_load(out.read_text())
        graded = [i for i in items if i.get("human_verdict") in {"pass", "fail"}]
        agree = sum(1 for i in graded if i["human_verdict"] == i["judge_verdict"])
        console.print(f"Judge agreed with you on {agree}/{len(graded)} answers.")
        return
    data = json.loads(results.read_text())
    judged = [r for r in data["results"] if r.get("judgement")]
    random.Random(0).shuffle(judged)
    items = [
        {
            "question_id": r["question_id"],
            "strategy": r["strategy"],
            "question": r["question"],
            "answer": r["answer"],
            "judge_verdict": "pass"
            if r["judgement"]["correctness"] >= 4 and r["judgement"]["groundedness"] >= 4
            else "fail",
            "judge_rationale": r["judgement"]["rationale"],
            "human_verdict": "",
        }
        for r in judged[:sample]
    ]
    out.write_text(yaml.safe_dump(items, sort_keys=False, allow_unicode=True, width=100))
    console.print(f"Wrote {len(items)} answers to grade: {out}")


@app.command("worker")
def worker(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    """Run the background indexing worker."""
    from repolens.worker import Worker

    _setup_logging(verbose)
    Worker().run_forever()


if __name__ == "__main__":
    app()

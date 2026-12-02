"""Server-rendered HTML pages. All interactivity is in static/app.js."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from markdown_it import MarkdownIt

from repolens.config import get_settings
from repolens.db import queries
from repolens.db.connection import connection
from repolens.retrieval.strategies import STRATEGIES
from repolens.web.schemas import repo_out

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
RESULTS_DIR = Path("evals/results")

EXAMPLE_REPOS = [
    "https://github.com/pallets/click",
    "https://github.com/pallets/flask",
    "https://github.com/psf/requests",
]
EXAMPLE_QUESTIONS = [
    "What happens to a request from the moment it arrives until a response is sent?",
    "Where is configuration loaded, and in what order are sources applied?",
    "Give me an overview of the main modules and how they fit together.",
    "How are errors turned into user-facing messages?",
]

_md = MarkdownIt("commonmark", {"html": False}).enable("table")


@router.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    with connection() as conn:
        repos = queries.list_repos(conn, limit=12, ready_only=True)
    return templates.TemplateResponse(
        request,
        "index.html",
        {"repos": [repo_out(r) for r in repos], "examples": EXAMPLE_REPOS},
    )


@router.get("/repos/{repo_id}", response_class=HTMLResponse)
def repo_page(request: Request, repo_id: int) -> HTMLResponse:
    with connection() as conn:
        repo = queries.get_repo(conn, repo_id)
        if repo is None:
            raise HTTPException(status_code=404, detail="Repository not found")
        job = queries.get_latest_job(conn, repo_id)
    out = repo_out(repo, job)
    return templates.TemplateResponse(
        request,
        "repo.html",
        {
            "repo": out,
            "strategies": [s for s, st in STRATEGIES.items() if st.chunker in repo.chunkers],
            "default_strategy": get_settings().default_strategy,
            "questions": EXAMPLE_QUESTIONS,
        },
    )


def latest_eval_report() -> tuple[str | None, str | None]:
    """(rendered HTML, folder name) of the newest eval report, if any."""
    if not RESULTS_DIR.is_dir():
        return None, None
    reports = sorted(RESULTS_DIR.glob("*/report.md"))
    if not reports:
        return None, None
    latest = reports[-1]
    return _md.render(latest.read_text()), latest.parent.name


@router.get("/stats", response_class=HTMLResponse)
def stats_page(request: Request) -> HTMLResponse:
    with connection() as conn:
        summary: dict[str, Any] = queries.stats_summary(conn)
        spend = queries.spend_today_usd(conn)
    report_html, report_name = latest_eval_report()
    return templates.TemplateResponse(
        request,
        "stats.html",
        {
            "summary": summary,
            "spend_today": spend,
            "budget": get_settings().daily_budget_usd,
            "report_html": report_html,
            "report_name": report_name,
        },
    )

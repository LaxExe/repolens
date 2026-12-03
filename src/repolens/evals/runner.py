"""Run every question with every strategy and collect the measurements.

For each dataset: make sure its repo is indexed at the pinned commit with both chunkers,
resolve expected symbols to line ranges, then run question × strategy in a small thread
pool. Results are cached on disk by (dataset, question, strategy, config hash), so
re-running after a change only pays for what changed.

`retrieval_only=True` skips the LLM entirely (RAG strategies only): it measures Recall@k
and MRR for free, which is the fastest way to iterate on retrieval.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from repolens.agent.runner import run_agent
from repolens.config import get_settings
from repolens.db import queries
from repolens.db.connection import connection
from repolens.evals.dataset import Dataset, Question
from repolens.evals.judge import judge
from repolens.evals.metrics import Span, Target, dedupe_spans, recall_at_k, reciprocal_rank
from repolens.generation import prompts
from repolens.generation.answerer import answer_rag
from repolens.ingest.pipeline import index_repo, prepare_repo
from repolens.observability.costs import llm_cost
from repolens.retrieval.retriever import retrieve
from repolens.retrieval.strategies import STRATEGIES

log = logging.getLogger(__name__)

ALL_STRATEGIES = [*STRATEGIES, "agent"]
CACHE_DIR = Path("evals/results/cache")

# Rough per-question costs for the up-front estimate (USD, default model).
EST_RAG = 0.08
EST_AGENT = 0.45
EST_JUDGE = 0.03


@dataclass
class CaseResult:
    dataset: str
    question_id: str
    category: str
    strategy: str
    question: str
    answer: str = ""
    status: str = "ok"
    citations: list[dict[str, Any]] = field(default_factory=list)
    spans: list[list[Any]] = field(default_factory=list)  # [path, start, end] in rank order
    recall_5: float = 0.0
    recall_10: float = 0.0
    reciprocal_rank: float = 0.0
    cost_usd: float = 0.0
    total_ms: int = 0
    judgement: dict[str, Any] | None = None
    judge_cost_usd: float = 0.0
    error: str | None = None

    @property
    def passed(self) -> bool | None:
        if not self.judgement:
            return None
        return self.judgement["correctness"] >= 4 and self.judgement["groundedness"] >= 4


@dataclass
class EvalRun:
    results: list[CaseResult]
    config: dict[str, Any]
    commits: dict[str, str]
    warnings: list[str] = field(default_factory=list)


def config_snapshot(retrieval_only: bool, judge_answers: bool) -> dict[str, Any]:
    s = get_settings()
    prompt_hash = hashlib.sha1(
        (prompts.RAG_SYSTEM + prompts.AGENT_SYSTEM_TEMPLATE + prompts.JUDGE_SYSTEM).encode()
    ).hexdigest()[:10]
    return {
        "llm_model": s.llm_model,
        "judge_model": s.judge_model,
        "effort_rag": s.llm_effort_rag,
        "effort_agent": s.llm_effort_agent,
        "embedding_model": s.embedding_model
        if s.embedding_provider in ("voyage", "gemini")
        else s.embedding_provider,
        "rerank_model": s.rerank_model if s.rerank_provider == "voyage" else s.rerank_provider,
        "candidates_per_retriever": s.candidates_per_retriever,
        "rerank_input": s.rerank_input,
        "final_top_k": s.final_top_k,
        "context_token_budget": s.context_token_budget,
        "agent_max_steps": s.agent_max_steps,
        "prompts": prompt_hash,
        "retrieval_only": retrieval_only,
        "judge": judge_answers,
    }


def estimate_cost(
    n_questions: int, strategies: list[str], judge_answers: bool, retrieval_only: bool
) -> float:
    if retrieval_only:
        return 0.0
    per_q = sum(EST_AGENT if s == "agent" else EST_RAG for s in strategies)
    if judge_answers:
        per_q += EST_JUDGE * len(strategies)
    return round(n_questions * per_q, 2)


def resolve_targets(repo_id: int, question: Question) -> tuple[list[Target], list[str]]:
    targets, warnings = [], []
    with connection() as conn:
        for exp in question.expected:
            if queries.get_file(conn, repo_id, exp.path) is None:
                warnings.append(f"{question.id}: expected file {exp.path} is not indexed")
                continue
            ranges: list[tuple[int, int]] = []
            if exp.symbol:
                ranges = queries.definition_ranges(conn, repo_id, exp.path, exp.symbol)
                if not ranges:
                    warnings.append(f"{question.id}: symbol {exp.symbol} not found in {exp.path}")
            if exp.lines:
                ranges.append(tuple(exp.lines))
            targets.append(Target(exp.path, tuple(ranges)))
    return targets, warnings


def _cache_key(ds: Dataset, q: Question, strategy: str, config: dict[str, Any]) -> str:
    payload = json.dumps(
        {"ds": ds.name, "commit": ds.commit, "q": q.model_dump(), "s": strategy, "c": config},
        sort_keys=True,
    )
    return hashlib.sha1(payload.encode()).hexdigest()


def _collect(events) -> tuple[dict[str, Any] | None, list[dict[str, Any]], str | None]:
    done, sources, error = None, [], None
    for event, data in events:
        if event == "sources":
            sources = data["chunks"]
        elif event == "done":
            done = data
        elif event == "error":
            error = data["message"]
    return done, sources, error


def run_case(
    ds: Dataset,
    repo: queries.RepoRow,
    q: Question,
    targets: list[Target],
    strategy: str,
    judge_answers: bool,
    retrieval_only: bool,
) -> CaseResult:
    result = CaseResult(ds.name, q.id, q.category, strategy, q.question)
    spans: list[Span]
    if retrieval_only:
        r = retrieve(repo.id, q.question, strategy)
        spans = [Span(c.path, c.start_line, c.end_line) for c in r.chunks]
    else:
        if strategy == "agent":
            done, _, error = _collect(run_agent(repo, q.question, log_to_db=False))
            evidence = (done or {}).get("evidence", [])
            spans = dedupe_spans(
                [Span(e["path"], e["start_line"], e["end_line"]) for e in evidence]
            )
        else:
            done, sources, error = _collect(answer_rag(repo, q.question, strategy, log_to_db=False))
            spans = [Span(c["path"], c["start_line"], c["end_line"]) for c in sources]
        if done is None:
            result.status, result.error = "error", error
        else:
            result.answer = done["answer"]
            result.status = done["status"]
            result.citations = done["citations"]
            result.cost_usd = done["cost_usd"]
            result.total_ms = done["total_ms"]

    result.spans = [[s.path, s.start_line, s.end_line] for s in spans]
    result.recall_5 = recall_at_k(spans, targets, 5)
    result.recall_10 = recall_at_k(spans, targets, 10)
    result.reciprocal_rank = reciprocal_rank(spans, targets)

    if judge_answers and not retrieval_only and result.answer:
        try:
            verdict, usage = judge(repo.id, q.question, q.reference_answer, result.answer,
                                   result.citations)  # fmt: skip
            result.judgement = verdict.model_dump()
            result.judge_cost_usd = llm_cost(usage, get_settings().judge_model)
        except Exception as exc:  # a judge failure shouldn't lose the answer
            log.warning("Judge failed on %s/%s: %s", q.id, strategy, exc)
    return result


def ensure_indexed(ds: Dataset) -> queries.RepoRow:
    repo = prepare_repo(ds.repo, ds.commit)
    return index_repo(repo, ["ast", "fixed"])


def run_eval(
    datasets: list[Dataset],
    strategies: list[str],
    *,
    limit: int | None = None,
    judge_answers: bool = True,
    retrieval_only: bool = False,
    workers: int = 4,
    use_cache: bool = True,
    on_result: Callable[[CaseResult], None] | None = None,
) -> EvalRun:
    for s in strategies:
        if s not in ALL_STRATEGIES:
            raise ValueError(f"Unknown strategy {s!r}; choose from {', '.join(ALL_STRATEGIES)}")
    if retrieval_only:
        strategies = [s for s in strategies if s != "agent"]
    config = config_snapshot(retrieval_only, judge_answers)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    jobs = []
    warnings: list[str] = []
    commits: dict[str, str] = {}
    for ds in datasets:
        repo = ensure_indexed(ds)
        commits[ds.name] = repo.commit_sha
        for q in ds.questions[:limit] if limit else ds.questions:
            targets, w = resolve_targets(repo.id, q)
            warnings.extend(w)
            for strategy in strategies:
                jobs.append((ds, repo, q, targets, strategy))

    results: list[CaseResult] = []

    def run_one(job) -> CaseResult:
        ds, repo, q, targets, strategy = job
        path = CACHE_DIR / f"{_cache_key(ds, q, strategy, config)}.json"
        if use_cache and path.exists():
            return CaseResult(**json.loads(path.read_text()))
        res = run_case(ds, repo, q, targets, strategy, judge_answers, retrieval_only)
        if res.status != "error":
            path.write_text(json.dumps(asdict(res)))
        return res

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(run_one, job) for job in jobs]
        for fut in as_completed(futures):
            res = fut.result()
            results.append(res)
            if on_result:
                on_result(res)

    order = {s: i for i, s in enumerate(ALL_STRATEGIES)}
    results.sort(key=lambda r: (r.dataset, r.question_id, order.get(r.strategy, 99)))
    return EvalRun(results=results, config=config, commits=commits, warnings=warnings)

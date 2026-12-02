"""Turn eval results into a markdown report (for humans and the README) and JSON (for tools)."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from repolens.evals.metrics import mean, percentile
from repolens.evals.runner import ALL_STRATEGIES, CaseResult, EvalRun

RESULTS_DIR = Path("evals/results")


def _fmt_pct(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:.0f}%"


def summarize(results: list[CaseResult]) -> dict[str, float | None]:
    judged = [r for r in results if r.judgement]
    cites = [c for r in results for c in r.citations]
    answered = [r for r in results if r.answer]
    return {
        "n": len(results),
        "recall_5": mean([r.recall_5 for r in results]),
        "recall_10": mean([r.recall_10 for r in results]),
        "mrr": mean([r.reciprocal_rank for r in results]),
        "pass_rate": mean([1.0 if r.passed else 0.0 for r in judged]) if judged else None,
        "correctness": mean([r.judgement["correctness"] for r in judged]) if judged else None,
        "groundedness": mean([r.judgement["groundedness"] for r in judged]) if judged else None,
        "citation_validity": mean([1.0 if c["valid"] else 0.0 for c in cites]) if cites else None,
        "answers_with_valid_citation": (
            mean([1.0 if any(c["valid"] for c in r.citations) else 0.0 for r in answered])
            if answered
            else None
        ),
        "cost": mean([r.cost_usd for r in answered]) if answered else None,
        "p50_ms": percentile([r.total_ms for r in answered], 50) if answered else None,
        "p95_ms": percentile([r.total_ms for r in answered], 95) if answered else None,
        "errors": sum(1 for r in results if r.status == "error"),
    }


def _by(results: list[CaseResult], key) -> dict[str, list[CaseResult]]:
    groups: dict[str, list[CaseResult]] = defaultdict(list)
    for r in results:
        groups[key(r)].append(r)
    return groups


def build_markdown(run: EvalRun) -> str:
    by_strategy = _by(run.results, lambda r: r.strategy)
    strategies = [s for s in ALL_STRATEGIES if s in by_strategy]
    n_questions = len({(r.dataset, r.question_id) for r in run.results})
    lines = [
        "# RepoLens evaluation report",
        "",
        f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC · {n_questions} questions · "
        f"{len(run.commits)} repositories",
        "",
        "## Results by strategy",
        "",
        "| Strategy | Recall@5 | Recall@10 | MRR | Pass rate | Correctness | Groundedness "
        "| Citation validity | $/question | p50 latency | p95 latency |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in strategies:
        m = summarize(by_strategy[s])
        lines.append(
            f"| `{s}` | {_fmt_pct(m['recall_5'])} | {_fmt_pct(m['recall_10'])} | "
            f"{m['mrr']:.2f} | {_fmt_pct(m['pass_rate'])} | "
            f"{'—' if m['correctness'] is None else f'{m["correctness"]:.2f}'} | "
            f"{'—' if m['groundedness'] is None else f'{m["groundedness"]:.2f}'} | "
            f"{_fmt_pct(m['citation_validity'])} | "
            f"{'—' if m['cost'] is None else f'${m["cost"]:.3f}'} | "
            f"{'—' if m['p50_ms'] is None else f'{m["p50_ms"] / 1000:.1f}s'} | "
            f"{'—' if m['p95_ms'] is None else f'{m["p95_ms"] / 1000:.1f}s'} |"
        )

    lines += ["", "## By question category", ""]
    categories = sorted({r.category for r in run.results})
    metric = "pass_rate" if any(r.judgement for r in run.results) else "recall_5"
    lines.append(f"Metric: **{metric.replace('_', ' ')}**")
    lines.append("")
    lines.append("| Category | " + " | ".join(f"`{s}`" for s in strategies) + " |")
    lines.append("|---|" + "---|" * len(strategies))
    for cat in categories:
        row = []
        for s in strategies:
            subset = [r for r in by_strategy[s] if r.category == cat]
            row.append(_fmt_pct(summarize(subset)[metric]) if subset else "—")
        lines.append(f"| {cat} | " + " | ".join(row) + " |")

    lines += ["", "## By repository", ""]
    lines.append("| Repository | " + " | ".join(f"`{s}` R@5" for s in strategies) + " |")
    lines.append("|---|" + "---|" * len(strategies))
    for ds, results in sorted(_by(run.results, lambda r: r.dataset).items()):
        cells = []
        for s in strategies:
            subset = [r for r in results if r.strategy == s]
            cells.append(_fmt_pct(summarize(subset)["recall_5"]) if subset else "—")
        lines.append(f"| {ds} | " + " | ".join(cells) + " |")

    if "agent" in by_strategy and "hybrid_rerank" in by_strategy:
        lines += _agent_vs_rag(run.results)

    lines += ["", "## Configuration", "", "```json", json.dumps(run.config, indent=2), "```", ""]
    lines += ["Commits:", ""] + [f"- {ds}: `{sha}`" for ds, sha in sorted(run.commits.items())]
    if run.warnings:
        lines += ["", "## Warnings", ""] + [f"- {w}" for w in run.warnings]
    return "\n".join(lines) + "\n"


def _agent_vs_rag(results: list[CaseResult]) -> list[str]:
    pairs: dict[tuple[str, str], dict[str, CaseResult]] = defaultdict(dict)
    for r in results:
        if r.strategy in {"agent", "hybrid_rerank"}:
            pairs[(r.dataset, r.question_id)][r.strategy] = r

    def score(r: CaseResult) -> float:
        if r.judgement:
            return r.judgement["correctness"] + r.judgement["groundedness"]
        return r.recall_5 * 10

    diffs = []
    for (_, qid), pair in pairs.items():
        if len(pair) == 2:
            diffs.append((score(pair["agent"]) - score(pair["hybrid_rerank"]), qid, pair))
    diffs.sort(key=lambda d: d[0], reverse=True)
    out = ["", "## Agent vs. hybrid_rerank: biggest differences", ""]
    out.append("| Question | Category | Δ score (agent − rag) | Agent cost | RAG cost |")
    out.append("|---|---|---|---|---|")
    for delta, qid, pair in diffs[:5] + diffs[-5:]:
        a, h = pair["agent"], pair["hybrid_rerank"]
        out.append(
            f"| {qid}: {a.question[:70]} | {a.category} | {delta:+.1f} | "
            f"${a.cost_usd:.3f} | ${h.cost_usd:.3f} |"
        )
    return out


def write_report(run: EvalRun, out_dir: Path | None = None) -> Path:
    out_dir = out_dir or RESULTS_DIR / datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.md").write_text(build_markdown(run))
    (out_dir / "results.json").write_text(
        json.dumps(
            {
                "config": run.config,
                "commits": run.commits,
                "warnings": run.warnings,
                "summary": {
                    s: summarize([r for r in run.results if r.strategy == s])
                    for s in ALL_STRATEGIES
                    if any(r.strategy == s for r in run.results)
                },
                "results": [asdict(r) for r in run.results],
            },
            indent=2,
        )
    )
    return out_dir / "report.md"

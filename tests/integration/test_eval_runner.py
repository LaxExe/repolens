"""The eval harness end to end on the sample repo, with fake embeddings and a fake LLM."""

from __future__ import annotations

import json

import pytest
from tests.conftest import SAMPLE_SHA

from repolens.evals import runner
from repolens.evals.dataset import Dataset
from repolens.evals.report import build_markdown, write_report

pytestmark = pytest.mark.integration


def _dataset() -> Dataset:
    return Dataset.model_validate(
        {
            "name": "sample",
            "repo": "https://github.com/acme/sample",
            "commit": SAMPLE_SHA,
            "questions": [
                {
                    "id": "s-1",
                    "question": "How does login check the password?",
                    "category": "explain",
                    "expected": [{"path": "app/auth.py", "symbol": "AuthService.login"}],
                    "reference_answer": "AuthService.login verifies the password hash.",
                },
                {
                    "id": "s-2",
                    "question": "Where is the database connection opened?",
                    "category": "locate",
                    "expected": [
                        {"path": "app/db.py", "symbol": "open_connection"},
                        {"path": "app/missing.py"},
                    ],
                    "reference_answer": "open_connection in app/db.py.",
                },
            ],
        }
    )


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    path = tmp_path / "cache"
    monkeypatch.setattr(runner, "CACHE_DIR", path)
    return path


def test_retrieval_only_run(db, fake_github, cache_dir, tmp_path) -> None:
    run = runner.run_eval(
        [_dataset()], ["baseline", "hybrid", "agent"], retrieval_only=True, workers=2
    )
    # The agent can't run without the LLM, so retrieval-only drops it.
    assert {r.strategy for r in run.results} == {"baseline", "hybrid"}
    assert len(run.results) == 4
    assert all(r.cost_usd == 0 and r.answer == "" for r in run.results)
    assert all(r.spans for r in run.results)
    assert any("app/missing.py" in w for w in run.warnings)
    assert run.commits == {"sample": SAMPLE_SHA}

    report = build_markdown(run)
    assert "| `hybrid` |" in report and "## Warnings" in report
    out = write_report(run, tmp_path / "report")
    data = json.loads((out.parent / "results.json").read_text())
    assert set(data["summary"]) == {"baseline", "hybrid"}


def test_full_run_with_judge_and_cache(db, fake_github, fake_llm, cache_dir) -> None:
    run = runner.run_eval([_dataset()], ["hybrid_rerank", "agent"], limit=1, workers=1)
    assert len(run.results) == 2
    rag = next(r for r in run.results if r.strategy == "hybrid_rerank")
    assert rag.answer and rag.status == "ok"
    assert rag.citations and rag.judgement is not None and rag.passed
    assert rag.recall_10 == 1.0
    assert len(list(cache_dir.glob("*.json"))) == 2

    # A second run is served from the cache: the LLM is not called again.
    prompts_before = len(fake_llm.prompts)
    again = runner.run_eval([_dataset()], ["hybrid_rerank", "agent"], limit=1, workers=1)
    assert len(fake_llm.prompts) == prompts_before
    assert [r.answer for r in again.results] == [r.answer for r in run.results]
    assert "Agent vs. hybrid_rerank" in build_markdown(again)


def test_unknown_strategy_is_rejected(db, fake_github, cache_dir) -> None:
    with pytest.raises(ValueError, match="Unknown strategy"):
        runner.run_eval([_dataset()], ["magic"])

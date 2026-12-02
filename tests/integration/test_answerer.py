"""RAG mode end to end with the fake LLM: events, citations, cost and the query log."""

from __future__ import annotations

import pytest

from repolens.config import get_settings
from repolens.db.connection import connection
from repolens.generation.answerer import answer_rag

pytestmark = pytest.mark.integration


def test_rag_answer_events(sample_repo, fake_llm) -> None:
    events = list(answer_rag(sample_repo, "How does login verify the password?"))
    kinds = [e for e, _ in events]
    assert kinds[0] == "stage" and "sources" in kinds and "token" in kinds
    assert kinds[-1] == "done"
    done = events[-1][1]
    assert done["valid_citations"] == 1
    invalid = [c for c in done["citations"] if not c["valid"]]
    assert invalid and invalid[0]["reason"] == "unknown_file"
    assert 'class="cite"' in done["html"]
    assert done["query_id"] and done["status"] == "ok"
    assert "<repo_map>" in fake_llm.prompts[0] and "Question: How does login" in fake_llm.prompts[0]

    with connection() as conn:
        row = conn.execute(
            "SELECT mode, strategy, input_tokens, retrieved, stage_ms FROM query_logs"
        ).fetchone()
    assert row[0] == "rag" and row[1] == "hybrid_rerank" and row[2] == 1000
    assert row[3] and "llm" in row[4]


def test_refusal(sample_repo) -> None:
    from tests.fakes import FakeLLM

    from repolens.generation.llm import set_llm

    set_llm(FakeLLM(rag_text="partial", rag_stop_reason="refusal"))
    try:
        done = list(answer_rag(sample_repo, "anything"))[-1][1]
    finally:
        set_llm(None)
    assert done["status"] == "refused" and "can't help" in done["answer"]


def test_budget_exceeded(sample_repo, fake_llm, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "daily_budget_usd", 0.0)
    events = list(answer_rag(sample_repo, "anything"))
    assert events == [("error", {"message": events[0][1]["message"], "status": "budget_exceeded"})]

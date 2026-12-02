"""LLM-as-judge: grade an answer against a human reference answer and the cited code.

Uses structured output, so the verdict always parses into the `Judgement` model. The judge
is calibrated against hand grading (see `repolens eval-calibrate`), because an uncalibrated
judge is just another opinion.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from repolens.config import get_settings
from repolens.db import queries
from repolens.db.connection import connection
from repolens.generation.llm import get_llm
from repolens.generation.prompts import JUDGE_SYSTEM, JUDGE_USER_TEMPLATE
from repolens.models import Usage

MAX_CITED_LINES = 400


class Judgement(BaseModel):
    correctness: int = Field(ge=1, le=5)
    groundedness: int = Field(ge=1, le=5)
    completeness: int = Field(ge=1, le=5)
    verdict: Literal["pass", "fail"]
    rationale: str

    @property
    def passed(self) -> bool:
        # Enforce the rule in code too, in case the model's verdict disagrees with its scores.
        return self.correctness >= 4 and self.groundedness >= 4


def cited_code(repo_id: int, citations: list[dict]) -> str:
    """The text of every valid citation, so the judge can check groundedness."""
    blocks, budget = [], MAX_CITED_LINES
    with connection() as conn:
        for c in citations:
            if not c.get("valid") or budget <= 0:
                continue
            f = queries.get_file(conn, repo_id, c["path"])
            if f is None:
                continue
            lines = f.content.split("\n")[c["start_line"] - 1 : c["end_line"]][:budget]
            budget -= len(lines)
            numbered = "\n".join(f"{n} | {line}" for n, line in enumerate(lines, c["start_line"]))
            blocks.append(f"{c['path']}:{c['start_line']}-{c['end_line']}\n{numbered}")
    return "\n\n".join(blocks) or "(no valid citations)"


def judge(
    repo_id: int, question: str, reference: str, answer: str, citations: list[dict]
) -> tuple[Judgement, Usage]:
    user = JUDGE_USER_TEMPLATE.format(
        question=question,
        reference=reference,
        candidate=answer,
        cited_code=cited_code(repo_id, citations),
    )
    return get_llm().parse(JUDGE_SYSTEM, user, Judgement, get_settings().judge_model)

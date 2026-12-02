"""Eval datasets: YAML files of questions with hand-checked expected code locations.

repo: https://github.com/pallets/flask
commit: <40-char sha>            # pinned, so results are reproducible
questions:
  - id: flask-001
    question: "Where does Flask match an incoming URL to a view function?"
    category: locate              # locate | explain | flow | overview
    expected:                     # a retrieval "hit" = overlap with any of these
      - path: src/flask/app.py
        symbol: Flask.dispatch_request
      - path: src/flask/ctx.py
        lines: [300, 340]
    reference_answer: >
      ...
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from repolens.ingest.github import validate_sha

DATASETS_DIR = Path("evals/datasets")


class Expected(BaseModel):
    path: str
    symbol: str | None = None
    lines: tuple[int, int] | None = None

    @model_validator(mode="after")
    def _check_lines(self) -> Expected:
        if self.lines and self.lines[0] > self.lines[1]:
            raise ValueError(f"lines must be [start, end] with start <= end: {self.lines}")
        return self


class Question(BaseModel):
    id: str
    question: str
    category: Literal["locate", "explain", "flow", "overview"]
    expected: list[Expected] = Field(min_length=1)
    reference_answer: str


class Dataset(BaseModel):
    repo: str
    commit: str
    questions: list[Question]
    name: str = ""

    @field_validator("commit")
    @classmethod
    def _sha(cls, value: str) -> str:
        return validate_sha(value)

    @model_validator(mode="after")
    def _unique_ids(self) -> Dataset:
        ids = [q.id for q in self.questions]
        if len(ids) != len(set(ids)):
            raise ValueError("question ids must be unique")
        return self


def load_dataset(path: Path) -> Dataset:
    data = yaml.safe_load(path.read_text())
    ds = Dataset.model_validate(data)
    ds.name = path.stem
    return ds


def load_datasets(paths: list[Path] | None = None) -> list[Dataset]:
    paths = paths or sorted(DATASETS_DIR.glob("*.yaml"))
    return [load_dataset(p) for p in paths]

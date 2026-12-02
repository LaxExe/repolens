"""The shipped datasets load, and the loader rejects malformed ones."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from repolens.evals.dataset import load_dataset, load_datasets


def test_shipped_datasets_load() -> None:
    datasets = load_datasets()
    assert {d.name for d in datasets} == {"flask", "fastapi", "requests", "click", "express"}
    for ds in datasets:
        assert len(ds.questions) == 20
        assert all(q.expected for q in ds.questions)
    categories = Counter(q.category for d in datasets for q in d.questions)
    assert set(categories) == {"locate", "explain", "flow", "overview"}


def _write(tmp_path: Path, data: dict) -> Path:
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


GOOD = {
    "repo": "https://github.com/acme/sample",
    "commit": "a" * 40,
    "questions": [
        {
            "id": "q1",
            "question": "Where is login?",
            "category": "locate",
            "expected": [{"path": "app/auth.py", "symbol": "AuthService.login"}],
            "reference_answer": "In AuthService.login.",
        }
    ],
}


def test_good_dataset(tmp_path: Path) -> None:
    ds = load_dataset(_write(tmp_path, GOOD))
    assert ds.name == "bad"
    assert ds.questions[0].expected[0].symbol == "AuthService.login"


@pytest.mark.parametrize(
    "change",
    [
        {"commit": "main"},
        {"questions": GOOD["questions"] * 2},  # duplicate ids
        {"questions": [{**GOOD["questions"][0], "category": "trivia"}]},
        {"questions": [{**GOOD["questions"][0], "expected": [{"path": "a.py", "lines": [9, 3]}]}]},
    ],
)
def test_bad_datasets_are_rejected(tmp_path: Path, change: dict) -> None:
    with pytest.raises(ValidationError):
        load_dataset(_write(tmp_path, {**GOOD, **change}))

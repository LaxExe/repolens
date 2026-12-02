"""Path safety and tool schemas (no database needed)."""

from __future__ import annotations

import pytest

from repolens.agent.tools import TOOLS, ToolError, normalize_path, summarize_call


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("app/auth.py", "app/auth.py"), ("./app//auth.py", "app/auth.py"), ("app/", "app")],
)
def test_normalize_ok(raw: str, expected: str) -> None:
    assert normalize_path(raw) == expected


@pytest.mark.parametrize(
    "raw", ["../etc/passwd", "app/../../x", "/etc/passwd", "~/x", "C:/x", "a/../b"]
)
def test_normalize_rejects_escapes(raw: str) -> None:
    with pytest.raises(ToolError):
        normalize_path(raw)


def test_root_only_when_allowed() -> None:
    assert normalize_path("", allow_root=True) == ""
    with pytest.raises(ToolError):
        normalize_path("")


def test_schemas_are_strict() -> None:
    names = [t["name"] for t in TOOLS]
    assert names == ["search_code", "read_file", "list_directory", "find_symbol", "grep_code"]
    for tool in TOOLS:
        schema = tool["input_schema"]
        assert tool["strict"] is True and schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])


def test_summaries() -> None:
    assert "app/auth.py 10" in summarize_call(
        "read_file", {"path": "app/auth.py", "start_line": 10}
    )

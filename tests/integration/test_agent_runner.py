"""Agent tools against the indexed sample repo, and the agent loop with a scripted fake LLM."""

from __future__ import annotations

import pytest
from tests.fakes import FakeLLM, text_response, tool_response

from repolens.agent.runner import run_agent
from repolens.agent.tools import MAX_READ_LINES, RepoTools
from repolens.config import get_settings
from repolens.generation.llm import set_llm

pytestmark = pytest.mark.integration


def test_read_file_pages_and_records_evidence(sample_repo) -> None:
    tools = RepoTools(sample_repo)
    result = tools.run("read_file", {"path": "app/auth.py", "start_line": 44, "end_line": 49})
    assert not result.is_error
    assert "44 |     def login" in result.text and "of 161" in result.text
    assert [(e.path, e.start_line, e.end_line) for e in result.evidence] == [
        ("app/auth.py", 44, 49)
    ]
    whole = tools.run("read_file", {"path": "app/auth.py", "start_line": 1, "end_line": 0})
    assert whole.evidence[0].end_line == min(161, MAX_READ_LINES)


def test_tool_errors_are_reported_not_raised(sample_repo) -> None:
    tools = RepoTools(sample_repo)
    for name, args in [
        ("read_file", {"path": "../../etc/passwd", "start_line": 1, "end_line": 0}),
        ("read_file", {"path": "missing.py", "start_line": 1, "end_line": 0}),
        ("grep_code", {"pattern": "(", "path_prefix": "", "regex": True}),
        ("grep_code", {"pattern": "x" * 500, "path_prefix": "", "regex": False}),
        ("nope", {}),
    ]:
        assert tools.run(name, args).is_error


def test_list_find_grep_search(sample_repo) -> None:
    tools = RepoTools(sample_repo)
    root = tools.run("list_directory", {"path": ""}).text
    assert "[dir]  app/ (3 files)" in root and "[file] README.md" in root
    found = tools.run("find_symbol", {"name": "AuthService.login"})
    assert "app/auth.py:44-49  AuthService.login (method)" in found.text
    grep = tools.run("grep_code", {"pattern": "PRAGMA", "path_prefix": "app", "regex": False})
    assert "app/db.py:11:" in grep.text and grep.evidence[0].start_line == 11
    rx = tools.run("grep_code", {"pattern": r"def \w+_hash", "path_prefix": "", "regex": True})
    assert "lookup_hash" in rx.text
    hits = tools.run("search_code", {"query": "open a database connection", "k": 3})
    assert "app/db.py" in hits.text and hits.evidence


def test_agent_loop(sample_repo) -> None:
    llm = FakeLLM(
        script=[
            tool_response(("find_symbol", {"name": "login"}), ("list_directory", {"path": "app"})),
            tool_response(("read_file", {"path": "app/auth.py", "start_line": 44, "end_line": 49})),
            text_response(
                "Login hashes the password and compares it [app/auth.py:44-49]. "
                "It never touches [app/db.py:8-12]."
            ),
        ]
    )
    set_llm(llm)
    try:
        events = list(run_agent(sample_repo, "How does login work?"))
    finally:
        set_llm(None)

    tools = [d["summary"] for e, d in events if e == "tool"]
    assert len(tools) == 3 and tools[0].startswith("🎯 find_symbol")
    done = events[-1][1]
    assert events[-1][0] == "done" and done["status"] == "ok"
    valid = {c["path"]: c["valid"] for c in done["citations"]}
    assert valid == {"app/auth.py": True, "app/db.py": False}  # db.py lines were never read
    assert done["tokens"]["cache_read"] == 3000

    # Both tool results of step 1 went back in ONE user message, matched by id.
    second_call_messages = llm.calls[1]["messages"]
    results = second_call_messages[-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["toolu_find_symbol_0", "toolu_list_directory_1"]
    assert all(call["tool_choice"] is None for call in llm.calls)


def test_agent_step_budget_forces_final_answer(sample_repo, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "agent_max_steps", 2)
    loop = tool_response(("list_directory", {"path": ""}))
    llm = FakeLLM(script=[loop, loop, text_response("Best effort answer.")])
    set_llm(llm)
    try:
        done = list(run_agent(sample_repo, "Explain everything"))[-1][1]
    finally:
        set_llm(None)
    assert done["status"] == "budget_reached" and done["answer"] == "Best effort answer."
    assert llm.calls[-1]["tool_choice"] == {"type": "none"}

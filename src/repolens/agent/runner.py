"""The agent loop: Claude explores the repository with tools, then answers.

    messages = [question]
    repeat (at most AGENT_MAX_STEPS):
        ask Claude (system prompt + repo map + tools + messages so far)
        if it wants tools: run every requested tool, send all results back in ONE message
        if it is done:     that's the answer
    if the budget runs out: tell it to answer now with what it has (tools disabled)

We write this loop ourselves (instead of a framework) so we can cap steps and tokens, stream
each tool call to the UI, log everything, and track the evidence every citation must match.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from typing import Any

from repolens.agent.tools import TOOLS, RepoTools, summarize_call
from repolens.config import get_settings
from repolens.db import queries
from repolens.generation.answerer import (
    BudgetExceeded,
    Event,
    answer_to_dict,
    check_budget,
    finalize,
)
from repolens.generation.llm import LLMError, LLMResponse, get_llm
from repolens.generation.prompts import AGENT_FINAL_NUDGE, AGENT_SYSTEM_TEMPLATE, REFUSAL_MESSAGE
from repolens.models import EvidenceRange, Usage
from repolens.observability.query_log import log_query
from repolens.observability.timing import StageTimer

log = logging.getLogger(__name__)


def agent_system_prompt(repo: queries.RepoRow) -> str:
    # Identical bytes on every step for this repo, so the prompt cache hits from step 2 on.
    return AGENT_SYSTEM_TEMPLATE.format(
        slug=repo.slug, short_sha=repo.short_sha, repo_map=repo.repo_map or ""
    )


def run_agent(
    repo: queries.RepoRow,
    question: str,
    client_ip_hash: str | None = None,
    log_to_db: bool = True,
) -> Iterator[Event]:
    settings = get_settings()
    timer = StageTimer()
    try:
        check_budget()
    except BudgetExceeded as exc:
        yield ("error", {"message": str(exc), "status": "budget_exceeded"})
        return

    llm = get_llm()
    tools = RepoTools(repo)
    system = agent_system_prompt(repo)
    messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
    usage = Usage()
    evidence: list[EvidenceRange] = []
    tool_calls: list[dict[str, Any]] = []
    response: LLMResponse | None = None
    status = "ok"
    final_text: str | None = None
    model: str | None = None

    def step(tool_choice: dict[str, Any] | None = None) -> LLMResponse:
        nonlocal model, usage
        with timer.stage("llm"):
            r = llm.create(system, messages, TOOLS, settings.llm_effort_agent, tool_choice)
        usage += r.usage
        model = r.model
        return r

    yield ("stage", {"stage": "exploring"})
    try:
        for step_no in range(1, settings.agent_max_steps + 1):
            response = step()
            if response.stop_reason == "refusal":
                status, final_text = "refused", REFUSAL_MESSAGE
                break
            # Keep the assistant turn exactly as returned (it may include thinking blocks).
            messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "pause_turn":
                continue
            if response.stop_reason != "tool_use" or not response.tool_uses:
                final_text = response.text
                if response.stop_reason == "max_tokens":
                    final_text += "\n\n_(answer truncated)_"
                break

            results = []
            for use in response.tool_uses:
                args = use["input"] if isinstance(use["input"], dict) else {}
                started = time.perf_counter()
                with timer.stage("tools"):
                    result = tools.run(use["name"], args)
                ms = int((time.perf_counter() - started) * 1000)
                usage.embed_tokens += result.usage_embed_tokens
                usage.rerank_tokens += result.usage_rerank_tokens
                evidence.extend(result.evidence)
                summary = summarize_call(use["name"], args)
                call = {
                    "step": step_no,
                    "name": use["name"],
                    "input": args,
                    "summary": summary,
                    "ms": ms,
                    "result_chars": len(result.text),
                    "is_error": result.is_error,
                }
                tool_calls.append(call)
                yield ("tool", call)
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": use["id"],
                        "content": result.text,
                        "is_error": result.is_error,
                    }
                )
            # All results for one assistant turn go back in a single user message.
            messages.append({"role": "user", "content": results})

            if usage.total_input_tokens > settings.agent_max_input_tokens:
                log.info("Agent token budget reached after step %d", step_no)
                break
        if final_text is None:
            # Out of steps or tokens: ask for an answer from what it has read, tools disabled.
            messages.append({"role": "user", "content": AGENT_FINAL_NUDGE})
            response = step(tool_choice={"type": "none"})
            final_text = response.text if response.stop_reason != "refusal" else REFUSAL_MESSAGE
            status = "refused" if response.stop_reason == "refusal" else "budget_reached"
    except LLMError as exc:
        yield ("error", {"message": str(exc), "retryable": exc.retryable})
        return

    yield ("token", {"text": final_text})
    answer = finalize(repo, final_text, evidence, usage, model, timer, status)
    answer.tool_calls = tool_calls
    total_ms = timer.elapsed_ms()
    if log_to_db:
        answer.query_id = log_query(
            answer,
            repo_id=repo.id,
            mode="agent",
            strategy=None,
            question=question,
            total_ms=total_ms,
            client_ip_hash=client_ip_hash,
        )
    data = answer_to_dict(answer)
    data["total_ms"] = total_ms
    data["evidence"] = [
        {"path": e.path, "start_line": e.start_line, "end_line": e.end_line} for e in evidence
    ]
    yield ("done", data)

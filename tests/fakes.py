"""Fake LLM client so answer generation and the agent loop run without the real API."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

from repolens.generation.llm import Completed, LLMResponse, TextDelta
from repolens.models import Usage


def text_response(text: str, stop_reason: str = "end_turn") -> LLMResponse:
    return LLMResponse(
        text=text,
        content=[{"type": "text", "text": text}],
        stop_reason=stop_reason,
        usage=Usage(input_tokens=1000, output_tokens=200),
        model="fake-model",
    )


def tool_response(*calls: tuple[str, dict[str, Any]], text: str = "") -> LLMResponse:
    content: list[dict[str, Any]] = [{"type": "text", "text": text}] if text else []
    uses = []
    for i, (name, args) in enumerate(calls):
        block = {"type": "tool_use", "id": f"toolu_{name}_{i}", "name": name, "input": args}
        content.append(block)
        uses.append({"id": block["id"], "name": name, "input": args})
    return LLMResponse(
        text=text,
        content=content,
        stop_reason="tool_use",
        usage=Usage(input_tokens=2000, output_tokens=100, cache_read_tokens=1500),
        model="fake-model",
        tool_uses=uses,
    )


class FakeLLM:
    """Scripted responses.

    - `stream_text` answers RAG questions. By default it cites the first chunk it was shown,
      so citation validation can be tested; pass `rag_text` to control the answer.
    - `create` pops responses from `script` (agent steps), recording every call.
    """

    def __init__(
        self,
        script: Sequence[LLMResponse] = (),
        rag_text: str | None = None,
        rag_stop_reason: str = "end_turn",
    ) -> None:
        self.script = list(script)
        self.rag_text = rag_text
        self.rag_stop_reason = rag_stop_reason
        self.calls: list[dict[str, Any]] = []
        self.prompts: list[str] = []
        self.judgement: dict[str, Any] = {
            "correctness": 4,
            "groundedness": 5,
            "completeness": 3,
            "verdict": "pass",
            "rationale": "Matches the reference.",
        }

    def stream_text(self, system: str, user: str, effort: str) -> Iterator[TextDelta | Completed]:
        self.prompts.append(user)
        text = self.rag_text
        if text is None:
            import re

            m = re.search(r'path="([^"]+)" lines="(\d+)-(\d+)"', user)
            text = (
                f"It is handled here [{m.group(1)}:{m.group(2)}-{m.group(3)}]. "
                "Also see [made/up.py:1-5]."
                if m
                else "I could not find it."
            )
        for i in range(0, len(text), 10):
            yield TextDelta(text[i : i + 10])
        yield Completed(text_response(text, self.rag_stop_reason))

    def create(self, system, messages, tools, effort, tool_choice=None) -> LLMResponse:
        self.calls.append(
            {
                "system": system,
                "messages": list(messages),
                "tools": tools,
                "tool_choice": tool_choice,
            }
        )
        if not self.script:
            return text_response("Final answer without citations.")
        return self.script.pop(0)

    def parse(self, system, user, output_format, model):
        """Judge calls: a passing verdict unless `judgement` was overridden."""
        self.prompts.append(user)
        return output_format(**self.judgement), Usage(input_tokens=100, output_tokens=20)

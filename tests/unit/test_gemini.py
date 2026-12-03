"""The Gemini client and embedder translate to and from our Anthropic-shaped interface.

No network: a stub stands in for the google-genai client.
"""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

import pytest
from google.genai import errors, types
from pydantic import BaseModel

from repolens.agent.tools import TOOLS
from repolens.embeddings import gemini as gemini_embed
from repolens.generation import gemini_llm
from repolens.generation.gemini_llm import (
    MISSING_GEMINI_KEY,
    GeminiLLM,
    convert_messages,
    convert_tools,
    response_from_gemini,
    usage_from_gemini,
)
from repolens.generation.llm import Completed, LLMError, TextDelta

MODEL = "gemini-3.1-flash-lite"


def _usage(**kw: int) -> types.GenerateContentResponseUsageMetadata:
    return types.GenerateContentResponseUsageMetadata(**kw)


def _response(parts: list[types.Part], finish=types.FinishReason.STOP, **usage: int):
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(content=types.Content(role="model", parts=parts), finish_reason=finish)
        ],
        usage_metadata=_usage(**usage),
    )


class StubModels:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = responses
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def generate_content_stream(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return iter(self.responses)


def _llm(responses: list[Any]) -> tuple[GeminiLLM, StubModels]:
    llm = GeminiLLM()
    models = StubModels(responses)
    llm._client = SimpleNamespace(models=models)  # type: ignore[assignment]
    return llm, models


def test_tools_become_function_declarations() -> None:
    [tool] = convert_tools(TOOLS)
    names = [d.name for d in tool.function_declarations or []]
    assert names == [t["name"] for t in TOOLS]
    assert tool.function_declarations[0].parameters_json_schema == TOOLS[0]["input_schema"]


def test_usage_splits_cached_and_counts_thinking_as_output() -> None:
    u = usage_from_gemini(
        _usage(
            prompt_token_count=1000,
            cached_content_token_count=400,
            candidates_token_count=50,
            thoughts_token_count=30,
        )
    )
    assert (u.input_tokens, u.cache_read_tokens, u.output_tokens) == (600, 400, 80)


def test_function_calls_become_tool_uses_and_round_trip() -> None:
    call = types.Part(
        function_call=types.FunctionCall(name="search_code", args={"query": "x", "k": 8}),
        thought_signature=b"sig",
    )
    r = response_from_gemini(_response([call], prompt_token_count=10), MODEL)
    assert r.stop_reason == "tool_use"
    [use] = r.tool_uses
    assert use["name"] == "search_code" and use["input"] == {"query": "x", "k": 8}
    assert use["id"].startswith("search_code#")

    messages = [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": r.content},
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": use["id"],
                    "content": "hits",
                    "is_error": False,
                }
            ],
        },
    ]
    contents = convert_messages(messages)
    assert [c.role for c in contents] == ["user", "model", "user"]
    # The model turn goes back unchanged, thought signature included.
    assert contents[1].parts[0].thought_signature == b"sig"
    fr = contents[2].parts[0].function_response
    assert fr.name == "search_code" and fr.response == {"result": "hits"}


def test_tool_error_is_sent_as_error() -> None:
    [content] = convert_messages(
        [
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "read_file#abc",
                        "content": "no such file",
                        "is_error": True,
                    }
                ],
            }
        ]
    )
    fr = content.parts[0].function_response
    assert fr.id == "abc" and fr.response == {"error": "no such file"}


@pytest.mark.parametrize(
    ("finish", "expected"),
    [
        (types.FinishReason.STOP, "end_turn"),
        (types.FinishReason.MAX_TOKENS, "max_tokens"),
        (types.FinishReason.SAFETY, "refusal"),
    ],
)
def test_finish_reasons(finish, expected) -> None:
    r = response_from_gemini(_response([types.Part(text="hi")], finish), MODEL)
    assert r.stop_reason == expected


def test_blocked_prompt_is_a_refusal() -> None:
    resp = types.GenerateContentResponse(
        prompt_feedback=types.GenerateContentResponsePromptFeedback(
            block_reason=types.BlockedReason.SAFETY
        )
    )
    assert response_from_gemini(resp, MODEL).stop_reason == "refusal"


def test_thoughts_are_not_part_of_the_answer() -> None:
    parts = [types.Part(text="thinking...", thought=True), types.Part(text="answer")]
    assert response_from_gemini(_response(parts), MODEL).text == "answer"


def test_create_disables_tools_for_the_final_answer() -> None:
    llm, models = _llm([_response([types.Part(text="done")])])
    r = llm.create("sys", [{"role": "user", "content": "q"}], TOOLS, "high", {"type": "none"})
    assert r.text == "done" and r.model == MODEL
    config = models.calls[0]["config"]
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.NONE
    assert config.thinking_config.thinking_level == types.ThinkingLevel.HIGH
    assert config.system_instruction == "sys"


def test_stream_text_yields_deltas_then_completed() -> None:
    chunks = [
        _response([types.Part(text="Hel")], finish=None),
        _response([types.Part(text="lo")], prompt_token_count=5, candidates_token_count=2),
    ]
    llm, _ = _llm(chunks)
    events = list(llm.stream_text("sys", "q", "medium"))
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["Hel", "lo"]
    final = events[-1]
    assert isinstance(final, Completed)
    assert final.response.text == "Hello" and final.response.stop_reason == "end_turn"
    assert final.response.usage.output_tokens == 2


class Verdict(BaseModel):
    score: int


def test_parse_returns_structured_output() -> None:
    resp = _response([types.Part(text='{"score": 4}')], prompt_token_count=3)
    llm, models = _llm([resp])
    parsed, usage = llm.parse("sys", "judge this", Verdict, MODEL)
    assert parsed == Verdict(score=4) and usage.input_tokens == 3
    assert models.calls[0]["config"].response_mime_type == "application/json"


def test_missing_key_is_a_clear_error() -> None:
    llm = GeminiLLM()
    with pytest.raises(LLMError) as info:
        list(llm.stream_text("sys", "q", "low"))
    assert str(info.value) == MISSING_GEMINI_KEY


def test_api_errors_are_wrapped() -> None:
    llm, _ = _llm([errors.ClientError(429, {"error": {"message": "slow down"}})])
    with pytest.raises(LLMError) as info:
        llm.create("sys", [{"role": "user", "content": "q"}], [], "low")
    assert info.value.retryable is True
    assert gemini_llm._wrap_error(errors.ServerError(503, {})).retryable is True


def test_embedder_prefixes_and_normalizes(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []

    def embed_content(**kwargs: Any) -> Any:
        calls.append(kwargs)
        return SimpleNamespace(
            embeddings=[SimpleNamespace(values=[3.0, 4.0]) for _ in kwargs["contents"]]
        )

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    from repolens.config import get_settings

    get_settings.cache_clear()
    try:
        emb = gemini_embed.GeminiEmbedder("gemini-embedding-2", 2)
    finally:
        monkeypatch.delenv("GEMINI_API_KEY")
        get_settings.cache_clear()
    emb._client = SimpleNamespace(models=SimpleNamespace(embed_content=embed_content))  # type: ignore[assignment]

    docs = emb.embed_documents(["def f(): pass", "class A: ..."])
    query = emb.embed_query("where is f?")
    assert calls[0]["contents"] == [
        "title: none | text: def f(): pass",
        "title: none | text: class A: ...",
    ]
    assert calls[1]["contents"] == ["task: code retrieval | query: where is f?"]
    assert calls[0]["config"].output_dimensionality == 2
    assert math.isclose(sum(v * v for v in docs.vectors[0]), 1.0)
    assert query.vectors[0] == pytest.approx([0.6, 0.8]) and docs.tokens > 0

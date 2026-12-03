"""The LLM client for Google's Gemini API (google-genai SDK), behind the same interface as
`AnthropicLLM`, so the answerer, the agent and the eval judge work unchanged.

The rest of the code speaks in Anthropic-shaped messages. This module translates:
- tools: each `{"name", "description", "input_schema"}` becomes a FunctionDeclaration
- assistant turns: we keep Gemini's own `Content` object in `LLMResponse.content` and send
  it back unchanged, because Gemini 3 models attach "thought signatures" to their parts and
  reject a follow-up request that drops them
- tool results: `{"type": "tool_result", "tool_use_id", ...}` becomes a function response.
  Our tool-use ids are `"<tool name>#<id>"`, because Gemini matches results by tool name
- `tool_choice={"type": "none"}` becomes function-calling mode NONE (the forced final answer)
- effort ("low" ... "max") becomes a thinking level
- finish reasons become our stop reasons: function calls -> "tool_use", STOP -> "end_turn",
  MAX_TOKENS -> "max_tokens", safety blocks -> "refusal"
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Sequence
from typing import Any, TypeVar

import httpx
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from repolens.config import get_settings
from repolens.generation.llm import (
    MAX_TOKENS,
    Completed,
    LLMError,
    LLMResponse,
    TextDelta,
)
from repolens.models import Usage

T = TypeVar("T", bound=BaseModel)

MISSING_GEMINI_KEY = "Gemini credentials are missing or invalid (GEMINI_API_KEY)."

# Retry rate limits and server errors in the SDK, with exponential backoff. The free tier
# has low per-minute limits, so a few retries matter.
RETRY = types.HttpRetryOptions(
    attempts=5, initial_delay=2.0, max_delay=30.0, http_status_codes=[429, 500, 502, 503, 504]
)

THINKING_LEVELS = {
    "low": types.ThinkingLevel.LOW,
    "medium": types.ThinkingLevel.MEDIUM,
    "high": types.ThinkingLevel.HIGH,
    "xhigh": types.ThinkingLevel.HIGH,
    "max": types.ThinkingLevel.HIGH,
}

REFUSAL_REASONS = {
    types.FinishReason.SAFETY,
    types.FinishReason.RECITATION,
    types.FinishReason.BLOCKLIST,
    types.FinishReason.PROHIBITED_CONTENT,
    types.FinishReason.SPII,
}


def usage_from_gemini(meta: Any) -> Usage:
    """Gemini counts cached tokens inside the prompt count and thinking tokens separately
    (billed as output); our Usage keeps them in the Anthropic-style buckets."""
    if meta is None:
        return Usage()
    prompt = int(meta.prompt_token_count or 0)
    cached = int(meta.cached_content_token_count or 0)
    tool_prompt = int(meta.tool_use_prompt_token_count or 0)
    output = int(meta.candidates_token_count or 0) + int(meta.thoughts_token_count or 0)
    return Usage(
        input_tokens=max(prompt - cached, 0) + tool_prompt,
        output_tokens=output,
        cache_read_tokens=cached,
    )


def convert_tools(tools: Sequence[dict[str, Any]]) -> list[types.Tool]:
    if not tools:
        return []
    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name=t["name"],
                    description=t.get("description", ""),
                    parameters_json_schema=t["input_schema"],
                )
                for t in tools
            ]
        )
    ]


def tool_name_from_id(tool_use_id: str) -> str:
    return tool_use_id.split("#", 1)[0]


def convert_messages(messages: list[dict[str, Any]]) -> list[types.Content]:
    """Anthropic-shaped messages -> Gemini contents."""
    contents: list[types.Content] = []
    for msg in messages:
        role = "model" if msg["role"] == "assistant" else "user"
        content = msg["content"]
        if isinstance(content, str):
            contents.append(types.Content(role=role, parts=[types.Part(text=content)]))
            continue
        parts: list[types.Part] = []
        for block in content:
            if isinstance(block, types.Content):
                contents.append(block)  # a model turn we got back earlier: send it unchanged
                continue
            kind = block.get("type") if isinstance(block, dict) else None
            if kind == "tool_result":
                tool_use_id = str(block["tool_use_id"])
                name = tool_name_from_id(tool_use_id)
                call_id = tool_use_id.split("#", 1)[1] if "#" in tool_use_id else None
                key = "error" if block.get("is_error") else "result"
                parts.append(
                    types.Part(
                        function_response=types.FunctionResponse(
                            id=call_id if call_id and not call_id.startswith("rl-") else None,
                            name=name,
                            response={key: block.get("content", "")},
                        )
                    )
                )
            elif kind == "text":
                parts.append(types.Part(text=block.get("text", "")))
        if parts:
            contents.append(types.Content(role=role, parts=parts))
    return contents


def _stop_reason(candidate: Any, has_calls: bool, blocked: bool) -> str:
    if blocked:
        return "refusal"
    if has_calls:
        return "tool_use"
    reason = getattr(candidate, "finish_reason", None)
    if reason in REFUSAL_REASONS:
        return "refusal"
    if reason == types.FinishReason.MAX_TOKENS:
        return "max_tokens"
    return "end_turn"


def response_from_gemini(response: Any, model: str) -> LLMResponse:
    candidates = response.candidates or []
    candidate = candidates[0] if candidates else None
    blocked = candidate is None and getattr(response, "prompt_feedback", None) is not None
    content = candidate.content if candidate is not None else None
    parts = (content.parts if content is not None else None) or []

    text = "".join(p.text for p in parts if p.text and not p.thought)
    tool_uses = []
    for p in parts:
        call = p.function_call
        if call is None:
            continue
        # Gemini may or may not give calls an id; ours always carries the tool name.
        call_id = call.id or f"rl-{uuid.uuid4().hex[:12]}"
        tool_uses.append(
            {"id": f"{call.name}#{call_id}", "name": call.name, "input": call.args or {}}
        )

    return LLMResponse(
        text=text,
        content=[content] if content is not None else [],
        stop_reason=_stop_reason(candidate, bool(tool_uses), blocked),
        usage=usage_from_gemini(response.usage_metadata),
        # Our model name (not response.model_version) so cost lookups match the price table.
        model=model,
        tool_uses=tool_uses,
    )


def _wrap_error(exc: Exception) -> LLMError:
    if isinstance(exc, errors.ClientError):
        if exc.code == 429:
            return LLMError("The AI service is rate limiting requests; try again shortly.", True)
        if exc.code in (401, 403) or "api key" in str(exc).lower():
            return LLMError(MISSING_GEMINI_KEY)
        return LLMError(f"AI service error ({exc.code}): {exc.message}")
    if isinstance(exc, errors.ServerError):
        return LLMError(f"AI service error ({exc.code}): {exc.message}", True)
    if isinstance(exc, httpx.HTTPError):
        return LLMError("Could not reach the AI service.", True)
    return LLMError(str(exc))


class GeminiLLM:
    def __init__(self) -> None:
        settings = get_settings()
        self.model = settings.llm_model
        self._api_key = settings.gemini_api_key or None
        self._client: genai.Client | None = None

    @property
    def client(self) -> genai.Client:
        # Created on first use so a missing key surfaces as a clear LLMError, not at import.
        if self._client is None:
            if not self._api_key:
                raise LLMError(MISSING_GEMINI_KEY)
            self._client = genai.Client(
                api_key=self._api_key, http_options=types.HttpOptions(retry_options=RETRY)
            )
        return self._client

    def _config(self, system: str, effort: str, **extra: Any) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=MAX_TOKENS,
            thinking_config=types.ThinkingConfig(
                thinking_level=THINKING_LEVELS.get(effort, types.ThinkingLevel.MEDIUM)
            ),
            # We run the tool loop ourselves (the agent records evidence per call).
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            **extra,
        )

    def stream_text(self, system: str, user: str, effort: str) -> Iterator[TextDelta | Completed]:
        text_parts: list[str] = []
        last: Any = None
        finish: Any = None
        try:
            stream = self.client.models.generate_content_stream(
                model=self.model,
                contents=[types.Content(role="user", parts=[types.Part(text=user)])],
                config=self._config(system, effort),
            )
            for chunk in stream:
                last = chunk
                cand = chunk.candidates[0] if chunk.candidates else None
                if cand is not None and cand.finish_reason is not None:
                    finish = cand
                parts = (cand.content.parts if cand and cand.content else None) or []
                for p in parts:
                    if p.text and not p.thought:
                        text_parts.append(p.text)
                        yield TextDelta(p.text)
        except (errors.APIError, httpx.HTTPError) as exc:
            raise _wrap_error(exc) from exc

        blocked = last is None or (not last.candidates and last.prompt_feedback is not None)
        text = "".join(text_parts)
        yield Completed(
            LLMResponse(
                text=text,
                content=[types.Content(role="model", parts=[types.Part(text=text)])],
                stop_reason=_stop_reason(finish, False, blocked and not text),
                usage=usage_from_gemini(last.usage_metadata if last is not None else None),
                model=self.model,
            )
        )

    def create(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: Sequence[dict[str, Any]],
        effort: str,
        tool_choice: dict[str, Any] | None = None,
    ) -> LLMResponse:
        extra: dict[str, Any] = {}
        gemini_tools = convert_tools(tools)
        if gemini_tools:
            extra["tools"] = gemini_tools
            mode = (
                types.FunctionCallingConfigMode.NONE
                if tool_choice and tool_choice.get("type") == "none"
                else types.FunctionCallingConfigMode.AUTO
            )
            extra["tool_config"] = types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode=mode)
            )
        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=convert_messages(messages),
                config=self._config(system, effort, **extra),
            )
        except (errors.APIError, httpx.HTTPError) as exc:
            raise _wrap_error(exc) from exc
        return response_from_gemini(response, self.model)

    def parse(self, system: str, user: str, output_format: type[T], model: str) -> tuple[T, Usage]:
        try:
            response = self.client.models.generate_content(
                model=model,
                contents=[types.Content(role="user", parts=[types.Part(text=user)])],
                config=self._config(
                    system,
                    "medium",
                    response_mime_type="application/json",
                    response_schema=output_format,
                ),
            )
        except (errors.APIError, httpx.HTTPError) as exc:
            raise _wrap_error(exc) from exc
        parsed = response.parsed
        if not isinstance(parsed, output_format):
            try:
                parsed = output_format.model_validate_json(response.text or "")
            except ValidationError as exc:
                raise LLMError("The judge model did not return a structured verdict.") from exc
        return parsed, usage_from_gemini(response.usage_metadata)

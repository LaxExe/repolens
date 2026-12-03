"""The LLM interface, plus its Anthropic implementation (Gemini lives in `gemini_llm.py`).

A thin wrapper around the Anthropic SDK, so the rest of the code never touches it directly.

What it handles:
- streaming text answers (RAG mode) and single tool-use steps (agent mode)
- structured output for the eval judge
- turning `response.usage` into our `Usage` (including prompt-cache tokens)
- refusals: `stop_reason == "refusal"` is surfaced instead of crashing
- server-side refusal fallbacks: if a safety classifier declines, the API re-runs the
  request on a fallback model inside the same call (beta `server-side-fallback-2026-07-01`)
- SDK errors -> `LLMError` with a `retryable` flag

Model notes (default `claude-opus-5-5`): thinking is always on, so we never send
`thinking={"type": "disabled"}`; depth is controlled with `output_config.effort`. Forced
`tool_choice` ("any"/"tool") is rejected by this model, so we only use "auto" and "none".

Tests replace the client with a fake via `set_llm()`.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

import anthropic
from pydantic import BaseModel

from repolens.config import get_settings
from repolens.models import Usage

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 16000
T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass
class LLMResponse:
    """One model response. `content` keeps the raw blocks so the agent can send them back."""

    text: str
    content: list[Any]
    stop_reason: str | None
    usage: Usage
    model: str
    tool_uses: list[dict[str, Any]] = field(default_factory=list)  # {"id", "name", "input"}


@dataclass
class TextDelta:
    text: str


@dataclass
class Completed:
    response: LLMResponse


class LLMClient(Protocol):
    def stream_text(
        self, system: str, user: str, effort: str
    ) -> Iterator[TextDelta | Completed]: ...

    def create(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: Sequence[dict[str, Any]],
        effort: str,
        tool_choice: dict[str, Any] | None = None,
    ) -> LLMResponse: ...

    def parse(
        self, system: str, user: str, output_format: type[T], model: str
    ) -> tuple[T, Usage]: ...


def usage_from(api_usage: Any) -> Usage:
    if api_usage is None:
        return Usage()
    return Usage(
        input_tokens=int(getattr(api_usage, "input_tokens", 0) or 0),
        output_tokens=int(getattr(api_usage, "output_tokens", 0) or 0),
        cache_read_tokens=int(getattr(api_usage, "cache_read_input_tokens", 0) or 0),
        cache_write_tokens=int(getattr(api_usage, "cache_creation_input_tokens", 0) or 0),
    )


def block_value(block: Any, key: str, default: Any = None) -> Any:
    """Read a field from an SDK content block or a plain dict (fakes use dicts)."""
    if isinstance(block, dict):
        return block.get(key, default)
    return getattr(block, key, default)


def _response_from(message: Any) -> LLMResponse:
    content = list(message.content)
    text = "".join(block_value(b, "text", "") for b in content if block_value(b, "type") == "text")
    tool_uses = [
        {
            "id": block_value(b, "id"),
            "name": block_value(b, "name"),
            "input": block_value(b, "input"),
        }
        for b in content
        if block_value(b, "type") == "tool_use"
    ]
    return LLMResponse(
        text=text,
        content=content,
        stop_reason=message.stop_reason,
        usage=usage_from(message.usage),
        model=message.model,
        tool_uses=tool_uses,
    )


def _wrap_error(exc: Exception) -> LLMError:
    # Most specific first: retryable (rate limits, overload, network) vs. permanent (400s).
    if isinstance(exc, anthropic.RateLimitError):
        return LLMError("The AI service is rate limiting requests; try again shortly.", True)
    if isinstance(exc, anthropic.AuthenticationError):
        return LLMError(MISSING_CREDENTIALS)
    if isinstance(exc, anthropic.APIStatusError):
        return LLMError(
            f"AI service error ({exc.status_code}): {exc.message}", exc.status_code >= 500
        )
    if isinstance(exc, anthropic.APIConnectionError):
        return LLMError("Could not reach the AI service.", True)
    if isinstance(exc, TypeError) and "authentication" in str(exc).lower():
        # The SDK raises TypeError before sending when no credentials are configured at all.
        return LLMError(MISSING_CREDENTIALS)
    return LLMError(str(exc))


MISSING_CREDENTIALS = "Anthropic credentials are missing or invalid (ANTHROPIC_API_KEY)."


class AnthropicLLM:
    def __init__(self) -> None:
        settings = get_settings()
        # Empty key -> None, so the SDK can fall back to other configured credentials.
        self._client = anthropic.Anthropic(api_key=settings.anthropic_api_key or None)
        self.model = settings.llm_model

    def stream_text(self, system: str, user: str, effort: str) -> Iterator[TextDelta | Completed]:
        try:
            with self._client.beta.messages.stream(
                model=self.model,
                max_tokens=MAX_TOKENS,
                betas=[FALLBACK_BETA],
                fallbacks="default",
                output_config={"effort": effort},
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
            ) as stream:
                for text in stream.text_stream:
                    yield TextDelta(text)
                final = stream.get_final_message()
        except anthropic.APIError as exc:
            raise _wrap_error(exc) from exc
        except TypeError as exc:
            if "authentication" not in str(exc).lower():
                raise
            raise _wrap_error(exc) from exc
        yield Completed(_response_from(final))

    def create(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: Sequence[dict[str, Any]],
        effort: str,
        tool_choice: dict[str, Any] | None = None,
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {}
        if tool_choice is not None:
            kwargs["tool_choice"] = tool_choice
        try:
            message = self._client.beta.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                betas=[FALLBACK_BETA],
                fallbacks="default",
                output_config={"effort": effort},
                # Automatic caching: the growing prefix (system + tools + earlier steps) is
                # reused across agent steps at ~10% of the input price.
                cache_control={"type": "ephemeral"},
                system=system,
                tools=list(tools),
                messages=messages,
                **kwargs,
            )
        except anthropic.APIError as exc:
            raise _wrap_error(exc) from exc
        except TypeError as exc:
            if "authentication" not in str(exc).lower():
                raise
            raise _wrap_error(exc) from exc
        return _response_from(message)

    def parse(self, system: str, user: str, output_format: type[T], model: str) -> tuple[T, Usage]:
        try:
            result = self._client.messages.parse(
                model=model,
                max_tokens=4000,
                output_config={"effort": "medium"},
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=output_format,
            )
        except anthropic.APIError as exc:
            raise _wrap_error(exc) from exc
        except TypeError as exc:
            if "authentication" not in str(exc).lower():
                raise
            raise _wrap_error(exc) from exc
        if result.stop_reason == "refusal" or result.parsed_output is None:
            raise LLMError("The judge model did not return a structured verdict.")
        return result.parsed_output, usage_from(result.usage)


_override: LLMClient | None = None
_default: LLMClient | None = None


def get_llm() -> LLMClient:
    """The configured client: Gemini (`LLM_PROVIDER=gemini`, the default) or Anthropic."""
    global _default
    if _override is not None:
        return _override
    if _default is None:
        if get_settings().llm_provider == "gemini":
            from repolens.generation.gemini_llm import GeminiLLM

            _default = GeminiLLM()
        else:
            _default = AnthropicLLM()
    return _default


def set_llm(client: LLMClient | None) -> None:
    """Replace the LLM client (tests). Pass None to restore the real one."""
    global _override
    _override = client

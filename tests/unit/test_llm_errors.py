"""SDK failures become LLMError with a user-facing message and a retryable flag."""

from __future__ import annotations

import pytest

from repolens.generation.llm import MISSING_CREDENTIALS, AnthropicLLM, LLMError


def test_missing_credentials_is_a_clear_error(monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    llm = AnthropicLLM()
    with pytest.raises(LLMError) as info:
        list(llm.stream_text("system", "question", "low"))
    assert str(info.value) == MISSING_CREDENTIALS
    assert info.value.retryable is False

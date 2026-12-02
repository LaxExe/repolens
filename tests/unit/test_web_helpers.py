"""SSE formatting/streaming and the rate limiter, without a database."""

from __future__ import annotations

import asyncio
import json
import time

import pytest
from starlette.requests import Request

from repolens.config import get_settings
from repolens.web import rate_limit
from repolens.web.rate_limit import RateLimiter, client_ip, ip_hash
from repolens.web.sse import KEEPALIVE, format_sse, stream_events


def test_format_sse_is_one_message() -> None:
    msg = format_sse("token", {"text": "line 1\nline 2"})
    assert msg.startswith("event: token\ndata: ")
    assert msg.endswith("\n\n") and msg.count("\n") == 3  # newlines inside data are escaped
    assert json.loads(msg.split("data: ", 1)[1]) == {"text": "line 1\nline 2"}


async def _collect(gen) -> list[str]:
    return [item async for item in gen]


def test_stream_events_relays_and_keeps_alive() -> None:
    def slow():
        yield ("stage", {"stage": "retrieving"})
        time.sleep(0.15)
        yield ("done", {"ok": True})

    out = asyncio.run(_collect(stream_events(slow(), keepalive_seconds=0.05)))
    assert out[0].startswith("event: stage")
    assert KEEPALIVE in out
    assert out[-1].startswith("event: done")


def test_stream_events_turns_crashes_into_error_event() -> None:
    def broken():
        yield ("stage", {"stage": "retrieving"})
        raise RuntimeError("boom")

    out = asyncio.run(_collect(stream_events(broken())))
    assert out[-1].startswith("event: error")
    assert "boom" not in out[-1]  # internal details are logged, not sent


def test_token_bucket_refills_over_time() -> None:
    limiter = RateLimiter(per_hour=2, name="test")
    assert limiter.hit("a", now=0) is None
    assert limiter.hit("a", now=0) is None
    wait = limiter.hit("a", now=0)
    assert wait == pytest.approx(1800)  # one token per 30 minutes
    assert limiter.hit("b", now=0) is None  # buckets are per client
    assert limiter.hit("a", now=1801) is None


def _request(headers: dict[str, str], host: str = "10.0.0.1") -> Request:
    return Request(
        {
            "type": "http",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": (host, 1234),
        }
    )


def test_forwarded_for_is_only_trusted_when_configured(monkeypatch) -> None:
    req = _request({"X-Forwarded-For": "203.0.113.9, 10.0.0.2"})
    assert client_ip(req) == "10.0.0.1"
    monkeypatch.setenv("TRUST_PROXY", "true")
    get_settings.cache_clear()
    try:
        assert client_ip(req) == "203.0.113.9"
    finally:
        monkeypatch.delenv("TRUST_PROXY")
        get_settings.cache_clear()


def test_ip_hash_hides_the_address() -> None:
    h = ip_hash("203.0.113.9")
    assert len(h) == 16 and "203" not in h
    assert h == ip_hash("203.0.113.9") != ip_hash("203.0.113.10")
    assert rate_limit._PROCESS_SALT  # random per process unless IP_HASH_SALT is set

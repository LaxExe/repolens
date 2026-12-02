"""Abuse protection: per-client token buckets and the global daily budget.

A token bucket holds up to `capacity` tokens and refills continuously at
`capacity / hour`. Each request takes one; an empty bucket means HTTP 429 with a
Retry-After header. Asking and indexing have separate buckets.

The buckets live in this process's memory, so with several web processes each one counts
separately. That is fine for a single-instance deployment; use Redis or Postgres for more.

Clients are keyed by a salted hash of their IP address, never the raw address. Behind a
reverse proxy set TRUST_PROXY=true so the first X-Forwarded-For address is used;
otherwise that header is ignored (anyone could forge it).
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from dataclasses import dataclass

from fastapi import HTTPException, Request

from repolens.config import get_settings
from repolens.observability.query_log import spend_today_usd

_PROCESS_SALT = secrets.token_hex(16)


@dataclass
class _Bucket:
    tokens: float
    updated: float


class RateLimiter:
    def __init__(self, per_hour: int, name: str) -> None:
        self.capacity = float(max(per_hour, 1))
        self.rate = self.capacity / 3600.0  # tokens per second
        self.name = name
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, now: float | None = None) -> float | None:
        """Take a token. Returns None if allowed, else seconds until one is available."""
        now = time.monotonic() if now is None else now
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = self._buckets[key] = _Bucket(self.capacity, now)
            bucket.tokens = min(self.capacity, bucket.tokens + (now - bucket.updated) * self.rate)
            bucket.updated = now
            if bucket.tokens >= 1:
                bucket.tokens -= 1
                if len(self._buckets) > 10_000:
                    self._prune(now)
                return None
            return (1 - bucket.tokens) / self.rate

    def check(self, key: str) -> None:
        retry_after = self.hit(key)
        if retry_after is not None:
            raise HTTPException(
                status_code=429,
                detail=f"Too many {self.name} requests. Try again in {int(retry_after) + 1}s.",
                headers={"Retry-After": str(int(retry_after) + 1)},
            )

    def _prune(self, now: float) -> None:
        # Buckets that would be full again carry no information; drop them.
        full_after = self.capacity / self.rate
        for key in [k for k, b in self._buckets.items() if now - b.updated > full_after]:
            del self._buckets[key]


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


def ip_hash(ip: str) -> str:
    salt = get_settings().ip_hash_salt or _PROCESS_SALT
    return hashlib.sha256(f"{salt}:{ip}".encode()).hexdigest()[:16]


def client_key(request: Request) -> str:
    return ip_hash(client_ip(request))


def budget_guard() -> None:
    """Refuse new LLM work once today's spend reaches DAILY_BUDGET_USD."""
    if spend_today_usd() >= get_settings().daily_budget_usd:
        raise HTTPException(
            status_code=503,
            detail="RepoLens has reached its daily usage budget. Please try again tomorrow.",
        )

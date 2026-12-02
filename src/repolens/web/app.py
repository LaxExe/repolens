"""The FastAPI application factory.

Run it with `uvicorn repolens.web.app:create_app --factory` (see `make dev`). A factory
(instead of a module-level `app`) means importing this module never touches settings or
the database, and each test gets a fresh app with fresh rate limiters.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles

from repolens.config import get_settings
from repolens.db.connection import close_pool, get_pool
from repolens.web import api, pages
from repolens.web.rate_limit import RateLimiter

log = logging.getLogger("repolens.web")
HERE = Path(__file__).parent
_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# Pages only load our own scripts and styles; nothing inline, nothing from other origins.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


def configure_logging() -> None:
    # No-op if logging is already configured (e.g. by tests or the CLI).
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    await asyncio.to_thread(get_pool)  # open the connection pool before the first request
    yield
    await asyncio.to_thread(close_pool)


async def request_context(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Tag each request with an id, add security headers, log one line per request."""
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if _REQUEST_ID.match(incoming) else uuid.uuid4().hex[:12]
    request.state.request_id = request_id
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("request id=%s %s %s failed", request_id, request.method, request.url.path)
        raise
    ms = int((time.perf_counter() - started) * 1000)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    if not request.url.path.startswith("/api/docs"):  # Swagger UI loads from a CDN
        response.headers["Content-Security-Policy"] = CSP
    # For streams this is time to first byte; the answer's own log line has the total.
    log.info(
        "request id=%s %s %s status=%d ms=%d",
        request_id, request.method, request.url.path, response.status_code, ms,
    )  # fmt: skip
    return response


def create_app() -> FastAPI:
    configure_logging()
    settings = get_settings()
    app = FastAPI(
        title="RepoLens",
        summary="Ask questions about any public GitHub repository.",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.ask_limiter = RateLimiter(settings.rate_limit_ask_per_hour, "question")
    app.state.index_limiter = RateLimiter(settings.rate_limit_index_per_hour, "indexing")
    app.middleware("http")(request_context)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.include_router(api.router)
    app.include_router(pages.router)
    return app

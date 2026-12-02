"""Server-Sent Events: the format, and a bridge from our (blocking) event generators.

An SSE stream is plain text over a long-lived HTTP response:

    event: token
    data: {"text": "The session is"}

    : keep-alive

Each message ends with a blank line; lines starting with ":" are comments that browsers
ignore (we send one every 15 seconds so proxies don't close an idle connection while
Claude is thinking).

`answer_rag` and `run_agent` are ordinary generators that block on the database and the
LLM. `stream_events` runs one in a worker thread and hands its events to the async
response through a queue, so the event loop never blocks. If the client disconnects, the
producer is told to stop at the next event.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import AsyncIterator, Iterator
from typing import Any

log = logging.getLogger(__name__)

KEEPALIVE_SECONDS = 15.0
KEEPALIVE = ": keep-alive\n\n"
_END = object()


def format_sse(event: str, data: dict[str, Any]) -> str:
    """One SSE message. JSON keeps `data` on a single line (newlines are escaped)."""
    return f"event: {event}\ndata: {json.dumps(data, default=str, separators=(',', ':'))}\n\n"


async def stream_events(
    events: Iterator[tuple[str, dict[str, Any]]],
    keepalive_seconds: float = KEEPALIVE_SECONDS,
) -> AsyncIterator[str]:
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[Any] = asyncio.Queue()
    stop = threading.Event()

    def produce() -> None:
        try:
            for item in events:
                loop.call_soon_threadsafe(queue.put_nowait, item)
                if stop.is_set():
                    break
        except Exception:  # never leave the client hanging without a final event
            log.exception("Event stream failed")
            item = ("error", {"message": "Something went wrong while answering."})
            loop.call_soon_threadsafe(queue.put_nowait, item)
        finally:
            close = getattr(events, "close", None)
            if close is not None:
                close()
            loop.call_soon_threadsafe(queue.put_nowait, _END)

    thread = threading.Thread(target=produce, name="sse-producer", daemon=True)
    thread.start()
    try:
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=keepalive_seconds)
            except TimeoutError:
                yield KEEPALIVE
                continue
            if item is _END:
                break
            event, data = item
            yield format_sse(event, data)
    finally:
        # Runs on normal completion and when the client goes away (the generator is closed).
        stop.set()

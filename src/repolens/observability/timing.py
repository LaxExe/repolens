"""A tiny stopwatch that records how many milliseconds each pipeline stage took.

timer = StageTimer()
with timer.stage("rerank"):
    ...
timer.ms  # {"rerank": 212}
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager


class StageTimer:
    def __init__(self) -> None:
        self.ms: dict[str, int] = {}
        self._start = time.perf_counter()

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            elapsed = int((time.perf_counter() - start) * 1000)
            self.ms[name] = self.ms.get(name, 0) + elapsed

    def mark(self, name: str) -> None:
        """Record the time since the timer was created (e.g. time to first token)."""
        self.ms.setdefault(name, self.elapsed_ms())

    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self._start) * 1000)

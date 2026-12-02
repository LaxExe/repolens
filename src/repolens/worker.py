"""The background indexing worker.

The web app never indexes inside a request (it can take minutes). Instead it inserts a row
into `index_jobs`; this process picks jobs up one at a time, runs the pipeline, and writes
progress back so the browser can show a live progress bar.

Run it with `repolens worker`. Several workers can run at once: `claim_next_job` uses
`FOR UPDATE SKIP LOCKED`, so each job is taken by exactly one of them.
"""

from __future__ import annotations

import logging
import signal
import time
from types import FrameType

from repolens.db import queries
from repolens.db.connection import connection
from repolens.ingest.file_filter import TooManyFiles
from repolens.ingest.github import InvalidRepoURL, RepoRejected
from repolens.ingest.pipeline import TooManyChunks, index_repo

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
IDLE_SLEEP_SECONDS = 2.0
# Errors that will fail the same way every time: don't retry them.
PERMANENT_ERRORS = (InvalidRepoURL, RepoRejected, TooManyFiles, TooManyChunks, ValueError)


class Worker:
    def __init__(self) -> None:
        self._stopping = False

    def stop(self, signum: int | None = None, frame: FrameType | None = None) -> None:
        log.info("Worker stopping after the current job")
        self._stopping = True

    def run_once(self) -> bool:
        """Process at most one job. Returns True if a job was processed."""
        with connection() as conn:
            job = queries.claim_next_job(conn)
        if job is None:
            return False

        with connection() as conn:
            repo = queries.get_repo(conn, job.repo_id)
        if repo is None:
            with connection() as conn:
                queries.finish_job(conn, job.id, "failed", "repo row disappeared")
            return True

        last_report = 0.0

        def progress(stage: str, done: int, total: int) -> None:
            nonlocal last_report
            now = time.monotonic()
            # Throttle DB writes to a few per second.
            if stage in {"done", "cloning", "scanning", "storing"} or now - last_report > 0.5:
                last_report = now
                with connection() as conn:
                    queries.update_job_progress(
                        conn, job.id, {"stage": stage, "done": done, "total": total}
                    )

        log.info("Indexing %s@%s (job %d, attempt %d)", repo.slug, repo.short_sha, job.id,
                 job.attempts)  # fmt: skip
        try:
            index_repo(repo, job.chunkers, progress)
        except PERMANENT_ERRORS as exc:
            log.warning("Job %d failed permanently: %s", job.id, exc)
            with connection() as conn:
                queries.finish_job(conn, job.id, "failed", str(exc)[:500])
        except Exception as exc:
            log.exception("Job %d failed", job.id)
            with connection() as conn:
                if job.attempts < MAX_ATTEMPTS:
                    queries.requeue_job(conn, job.id, str(exc)[:500])
                else:
                    queries.finish_job(conn, job.id, "failed", str(exc)[:500])
        else:
            with connection() as conn:
                queries.finish_job(conn, job.id, "done")
        return True

    def run_forever(self) -> None:
        signal.signal(signal.SIGINT, self.stop)
        signal.signal(signal.SIGTERM, self.stop)
        log.info("Worker started; waiting for jobs")
        while not self._stopping:
            if not self.run_once():
                time.sleep(IDLE_SLEEP_SECONDS)

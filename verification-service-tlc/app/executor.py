"""Runs verification jobs in the background.

For now jobs run inside the API process, limited to `max_concurrent_jobs` at
a time; the rest wait as "queued". The next step is to move this into separate
worker processes behind a queue (e.g. Redis), so the API stays responsive and
workers can run on other (GPU) machines.
"""

import logging
import threading
from datetime import datetime, timezone

from .models import JobResult, JobStatus, Tool
from .runners import Runner
from .storage import JobStore

log = logging.getLogger(__name__)


class JobExecutor:
    def __init__(self, store: JobStore, runners: dict[Tool, Runner], max_concurrent_jobs: int):
        self.store = store
        self.runners = runners
        self._slots = threading.Semaphore(max_concurrent_jobs)

    def execute(self, job_id: str) -> None:
        with self._slots:
            job = self.store.get(job_id)
            if job is None:  # deleted while queued
                return
            job.status = JobStatus.running
            job.started_at = _now()
            self.store.save(job)
            log.info("job %s: running %s on %s", job.id, job.tool.value, job.spec)

            try:
                outcome = self.runners[job.tool].run(
                    job_id=job.id,
                    spec_dir=self.store.spec_dir(job.id),
                    spec=job.spec,
                    config=job.config,
                    work_dir=self.store.work_dir(job.id),
                    log_path=self.store.log_path(job.id),
                    timeout_s=job.timeout_s,
                )
                job.status, job.result = outcome.status, outcome.result
            except Exception as exc:  # never leave a job stuck in "running"
                log.exception("job %s crashed", job.id)
                job.status = JobStatus.error
                job.result = JobResult(summary=f"Internal error: {exc}")

            job.finished_at = _now()
            self.store.save(job)
            log.info("job %s: %s (%.1fs)", job.id, job.status.value, job.duration_s or 0)


def _now() -> datetime:
    return datetime.now(timezone.utc)

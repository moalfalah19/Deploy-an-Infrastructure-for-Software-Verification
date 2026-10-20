"""Job storage on disk.

Each job gets its own folder:

    data/jobs/<job_id>/
        job.json      job metadata, status and result
        spec/         the uploaded files
        output.log    everything the verification tool printed
        work/         scratch space for the tool (state files, trace dumps)

Plain files keep this easy to inspect and debug. A database (SQLite/PostgreSQL)
can replace it later without changing the API.
"""

import shutil
import threading
from pathlib import Path

from .models import Job


class JobStore:
    def __init__(self, root: Path):
        self.root = root / "jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def job_dir(self, job_id: str) -> Path:
        return self.root / job_id

    def spec_dir(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "spec"

    def work_dir(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "work"

    def log_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "output.log"

    def save(self, job: Job) -> None:
        path = self.job_dir(job.id) / "job.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with self._lock:
            tmp.write_text(job.model_dump_json(indent=2))
            tmp.replace(path)  # atomic, so readers never see a half-written file

    def get(self, job_id: str) -> Job | None:
        path = self.job_dir(job_id) / "job.json"
        if not path.is_file():
            return None
        return Job.model_validate_json(path.read_text())

    def list(self) -> list[Job]:
        jobs = [self.get(p.name) for p in self.root.iterdir() if p.is_dir()]
        return sorted((j for j in jobs if j), key=lambda j: j.created_at, reverse=True)

    def delete(self, job_id: str) -> None:
        shutil.rmtree(self.job_dir(job_id), ignore_errors=True)

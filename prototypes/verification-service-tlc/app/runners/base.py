"""The interface every verification tool runner implements.

To support a new tool (Quint, Lean, Isabelle), write a class with these
methods and register it in runners/__init__.py.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..models import JobResult, JobStatus
from ..sandbox import Sandbox


@dataclass
class RunOutcome:
    status: JobStatus
    result: JobResult


class Runner(Protocol):
    name: str
    sandbox: Sandbox

    def available(self) -> bool:
        """True if the tool is installed and can run jobs."""
        ...

    def run(
        self,
        job_id: str,
        spec_dir: Path,
        spec: str,
        config: str,
        work_dir: Path,
        log_path: Path,
        timeout_s: int,
    ) -> RunOutcome:
        """Check `spec` (with `config`) inside `spec_dir`, writing tool output to `log_path`."""
        ...

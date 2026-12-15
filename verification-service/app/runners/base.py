"""The interface every verification tool runner implements.

To support a new tool (Quint, Lean, Isabelle), write a class with these
methods and register it in runners/__init__.py. See tlc.py and apalache.py.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..models import Job, JobResult, JobStatus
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

    def run(self, job: Job, spec_dir: Path, work_dir: Path, log_path: Path) -> RunOutcome:
        """Check `job.spec` inside `spec_dir`, writing the tool's output to `log_path`.

        `work_dir` is for result files the runner reads back (e.g. a counterexample).
        """
        ...

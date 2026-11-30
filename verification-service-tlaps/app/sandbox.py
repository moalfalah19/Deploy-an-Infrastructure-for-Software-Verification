"""Where verification tools run: directly on the server, or in a Docker sandbox.

Uploaded specs are untrusted. TLA+ alone can read and write files (the Json
module's JsonSerialize/JsonDeserialize), and any job can try to use all the
CPU, memory or disk. The Docker sandbox runs each job in a fresh container
that can only see its own files and has hard resource limits.

Both sandboxes have the same interface, so runners don't need to know which
one is used:

    paths = sandbox.paths(spec_dir, work_dir)    # where the tool sees its files
    outcome = sandbox.execute(job_id, cmd, spec_dir, work_dir, log, timeout_s)
"""

import logging
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Protocol

log = logging.getLogger(__name__)

JOB_LABEL = "verify-service.job"
# Which service instance started a container. Several instances (or the tests)
# can share one Docker host; each only cleans up its own containers.
INSTANCE_LABEL = "verify-service.instance"


@dataclass
class ToolPaths:
    """Paths as the tool sees them (inside the container, or on the host)."""

    spec: str     # the uploaded files (read-only in the sandbox)
    out: str      # results the server reads back afterwards, e.g. trace.json
    scratch: str  # temporary state files; thrown away after the job


@dataclass
class ExecResult:
    exit_code: int | None
    timed_out: bool = False
    out_of_memory: bool = False


class SandboxError(RuntimeError):
    """The sandbox itself failed (e.g. Docker not running), not the job."""


class Sandbox(Protocol):
    name: str

    def available(self) -> bool: ...

    def paths(self, spec_dir: Path, work_dir: Path) -> ToolPaths: ...

    def execute(
        self, job_id: str, cmd: list[str], spec_dir: Path, work_dir: Path, log_file: IO, timeout_s: int
    ) -> ExecResult: ...

    def cleanup_orphans(self) -> None: ...


class NoSandbox:
    """Runs the tool as a normal process on the server. For development only:
    a job can read and write anything the server process can."""

    name = "none"

    def __init__(self, required_files: list[Path]):
        self.required_files = required_files

    def available(self) -> bool:
        return all(f.is_file() for f in self.required_files)

    def paths(self, spec_dir: Path, work_dir: Path) -> ToolPaths:
        return ToolPaths(spec=str(spec_dir), out=str(work_dir), scratch=str(work_dir / "scratch"))

    def execute(self, job_id, cmd, spec_dir, work_dir, log_file, timeout_s) -> ExecResult:
        (work_dir / "scratch").mkdir(parents=True, exist_ok=True)
        try:
            proc = subprocess.run(
                cmd, cwd=spec_dir, stdout=log_file, stderr=subprocess.STDOUT, timeout=timeout_s
            )
        except subprocess.TimeoutExpired:
            return ExecResult(exit_code=None, timed_out=True)
        except FileNotFoundError as exc:
            raise SandboxError(f"Program not found: {cmd[0]}") from exc
        return ExecResult(exit_code=proc.returncode)

    def cleanup_orphans(self) -> None:
        pass


@dataclass
class DockerSandbox:
    """Runs each job in its own locked-down Docker container.

    The container sees only:
        /spec     the job's uploaded files, read-only
        /out      the job's work folder on the host, for results (trace.json)
        /scratch  in-memory scratch space with a size limit (the tool's temporary files)
        /tmp      small in-memory temp folder
    Everything else is read-only, there is no network, and CPU, memory and the
    number of processes are limited.
    """

    image: str
    memory: str = "2g"
    cpus: str = "2"
    pids_limit: int = 256
    scratch_size: str = "1g"
    # Allow loading native libraries from /scratch. Docker mounts tmpfs as
    # "noexec" by default; Apalache needs this to load its bundled Z3 solver.
    scratch_exec: bool = False
    docker_bin: str = "docker"
    # Non-root user that exists in the image (see sandbox/tlc/Dockerfile).
    user: str = "10001:10001"
    instance: str = "default"
    # Run the image for this platform, e.g. "linux/amd64" for a tool that only
    # exists for x86-64. Docker emulates it on other machines.
    platform: str | None = None

    name = "docker"

    def available(self) -> bool:
        if shutil.which(self.docker_bin) is None:
            return False
        result = subprocess.run(
            [self.docker_bin, "image", "inspect", self.image],
            capture_output=True,
            timeout=15,
        )
        return result.returncode == 0

    def paths(self, spec_dir: Path, work_dir: Path) -> ToolPaths:
        return ToolPaths(spec="/spec", out="/out", scratch="/scratch")

    def docker_args(self, job_id: str, spec_dir: Path, work_dir: Path) -> list[str]:
        return [
            self.docker_bin, "run",
            "--name", container_name(job_id),
            "--label", f"{JOB_LABEL}={job_id}",
            "--label", f"{INSTANCE_LABEL}={self.instance}",
            *(["--platform", self.platform] if self.platform else []),
            # No network: the job can't download anything or send data out.
            "--network", "none",
            # Not root, no extra Linux privileges, and no way to gain them.
            "--user", self.user,
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            # Resource limits, so one job can't slow down or crash the others.
            "--memory", self.memory,
            "--memory-swap", self.memory,  # same as --memory: no swap
            "--cpus", self.cpus,
            "--pids-limit", str(self.pids_limit),
            # The container's own filesystem is read-only; only these are writable.
            "--read-only",
            "--tmpfs", f"/scratch:rw,{'exec,' if self.scratch_exec else ''}size={self.scratch_size}",
            "--tmpfs", "/tmp:rw,size=64m",
            "-v", f"{spec_dir.resolve()}:/spec:ro",
            "-v", f"{work_dir.resolve()}:/out:rw",
            "-w", "/spec",
            self.image,
        ]

    def execute(self, job_id, cmd, spec_dir, work_dir, log_file, timeout_s) -> ExecResult:
        # The container user is not the server's user, so it needs permission
        # to write results into this job's (and only this job's) work folder.
        work_dir.mkdir(parents=True, exist_ok=True)
        work_dir.chmod(0o777)

        name = container_name(job_id)
        try:
            try:
                proc = subprocess.run(
                    self.docker_args(job_id, spec_dir, work_dir) + cmd,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    timeout=timeout_s,
                )
            except subprocess.TimeoutExpired:
                # Stopping the `docker run` client does not stop the container.
                self._docker("kill", name)
                return ExecResult(exit_code=None, timed_out=True)
            except FileNotFoundError as exc:
                raise SandboxError(f"Docker not found: {self.docker_bin}") from exc

            if proc.returncode == 125:  # `docker run` itself failed
                raise SandboxError("Docker could not start the container (see the job logs)")
            oom = self._docker("inspect", "-f", "{{.State.OOMKilled}}", name).strip() == "true"
            return ExecResult(exit_code=proc.returncode, out_of_memory=oom)
        finally:
            self._docker("rm", "-f", name)

    def cleanup_orphans(self) -> None:
        """Remove this instance's job containers left behind if the server was stopped mid-job."""
        ids = self._docker("ps", "-aq", "--filter", f"label={INSTANCE_LABEL}={self.instance}").split()
        if ids:
            log.info("removing %d leftover job container(s)", len(ids))
            self._docker("rm", "-f", *ids)

    def _docker(self, *args: str) -> str:
        try:
            result = subprocess.run(
                [self.docker_bin, *args], capture_output=True, text=True, timeout=30
            )
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return result.stdout


def container_name(job_id: str) -> str:
    return f"verify-job-{job_id}"

"""Runner for TLC, the explicit-state model checker for TLA+."""

import json
import re
from pathlib import Path

from ..models import JobResult, JobStatus, TraceState
from ..sandbox import Sandbox, ToolPaths
from .base import RunOutcome

# TLC exit codes (tlc2.output.EC.ExitStatus).
VIOLATIONS = {
    10: "assumption",
    11: "deadlock",
    12: "invariant",
    13: "property",  # temporal/liveness property
    14: "assert",
}
ERRORS = {
    150: "Could not parse the TLA+ spec",
    151: "Could not parse the model config (.cfg) file",
    152: "The state space is too large",
    153: "TLC system error",
}

STATS_RE = re.compile(r"([\d,]+) states generated, ([\d,]+) distinct states found")
DEPTH_RE = re.compile(r"The depth of the complete state graph search is ([\d,]+)")
INVARIANT_RE = re.compile(r"^Error: Invariant (\S+) is violated", re.MULTILINE)
PROPERTY_RE = re.compile(r"^Error: Temporal properties were violated", re.MULTILINE)


class TLCRunner:
    name = "tlc"

    def __init__(self, sandbox: Sandbox, classpath: str, java_bin: str = "java", workers: str = "auto"):
        """`classpath` (tla2tools.jar plus module libraries) and `java_bin` are
        paths as seen inside the sandbox."""
        self.sandbox = sandbox
        self.classpath = classpath
        self.java_bin = java_bin
        self.workers = workers

    def available(self) -> bool:
        return self.sandbox.available()

    def command(self, spec: str, config: str, paths: ToolPaths) -> list[str]:
        return [
            self.java_bin,
            "-XX:+UseParallelGC",  # recommended by TLC for throughput
            # Leave room in the memory limit for TLC's off-heap memory and scratch files.
            "-XX:MaxRAMPercentage=50",
            "-cp", self.classpath,
            "tlc2.TLC",
            "-workers", self.workers,
            "-nowarning",
            "-noGenerateSpecTE",  # don't write extra trace-explorer files into the spec folder
            "-metadir", f"{paths.scratch}/states",
            "-dumpTrace", "json", f"{paths.out}/trace.json",
            "-config", config,
            spec,
        ]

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
        work_dir.mkdir(parents=True, exist_ok=True)
        cmd = self.command(spec, config, self.sandbox.paths(spec_dir, work_dir))
        with log_path.open("w") as log:
            exec_result = self.sandbox.execute(job_id, cmd, spec_dir, work_dir, log, timeout_s)

        if exec_result.timed_out:
            return RunOutcome(
                JobStatus.timeout,
                JobResult(summary=f"TLC did not finish within {timeout_s} seconds"),
            )
        if exec_result.out_of_memory:
            return RunOutcome(
                JobStatus.error,
                JobResult(summary="TLC ran out of memory and was stopped", exit_code=exec_result.exit_code),
            )
        output = log_path.read_text(errors="replace")
        return parse_result(exec_result.exit_code, output, work_dir / "trace.json")


def parse_result(exit_code: int, output: str, trace_file: Path) -> RunOutcome:
    """Turn TLC's exit code and output into a structured result."""
    result = JobResult(summary="", exit_code=exit_code)

    if m := STATS_RE.search(output):
        result.states_generated = _int(m.group(1))
        result.distinct_states = _int(m.group(2))
    if m := DEPTH_RE.search(output):
        result.depth = _int(m.group(1))

    if exit_code == 0:
        result.summary = "Model checking completed. No error has been found."
        return RunOutcome(JobStatus.passed, result)

    if exit_code in VIOLATIONS:
        result.violation = VIOLATIONS[exit_code]
        if m := INVARIANT_RE.search(output):
            result.property = m.group(1)
            result.summary = f"Invariant {result.property} is violated"
        elif result.violation == "deadlock":
            result.summary = "Deadlock reached"
        elif PROPERTY_RE.search(output):
            result.summary = "Temporal properties were violated"
        else:
            result.summary = _first_error_line(output) or f"Violation: {result.violation}"
        result.trace = _read_trace(trace_file)
        return RunOutcome(JobStatus.failed, result)

    result.summary = ERRORS.get(exit_code, f"TLC exited with code {exit_code}")
    result.details = _parse_error_details(output) or _first_error_line(output)
    return RunOutcome(JobStatus.error, result)


def _read_trace(trace_file: Path) -> list[TraceState]:
    """Read the counterexample TLC wrote with `-dumpTrace json`.

    Format: {"counterexample": {"state": [[1, {vars}], ...],
                                "action": [[[from, {vars}], {name, location}, [to, {vars}]], ...]}}
    """
    if not trace_file.is_file():
        return []
    data = json.loads(trace_file.read_text())["counterexample"]

    # Which action led into each state.
    actions = {}
    for _src, action, (dst_index, _dst_vars) in data.get("action", []):
        actions[dst_index] = action

    trace = []
    for index, variables in data["state"]:
        action = actions.get(index)
        trace.append(
            TraceState(
                index=index,
                action=action["name"] if action else "Initial predicate",
                location=_format_location(action.get("location")) if action else None,
                variables=variables,
            )
        )
    return trace


def _format_location(loc: dict | None) -> str | None:
    if not loc:
        return None
    return (
        f"{loc['module']}.tla line {loc['beginLine']}, col {loc['beginColumn']} "
        f"to line {loc['endLine']}, col {loc['endColumn']}"
    )


def _parse_error_details(output: str) -> str | None:
    """Extract the useful part of a SANY parse or semantic error."""
    if "***Parse Error***" in output:  # syntax error
        block = output.split("***Parse Error***", 1)[1]
        return block.split("Residual stack trace", 1)[0].strip() or None

    # e.g. "Cannot find source file for module X" or "Unknown operator: `Foo'"
    for marker in ("Semantic errors:", "Fatal errors while parsing"):
        if marker in output:
            block = output.split(marker, 1)[1].split("Starting...", 1)[0]
            lines: list[str] = []
            for line in block.splitlines()[1:]:  # skip the rest of the marker line
                line = line.strip()
                if line and not line.startswith("*** Errors") and line not in lines:
                    lines.append(line)  # SANY prints some errors twice
            return "\n".join(lines) or None
    return None


def _first_error_line(output: str) -> str | None:
    for line in output.splitlines():
        if line.startswith("Error:") and "behavior up to this point" not in line:
            return line.removeprefix("Error:").strip()
    return None


def _int(text: str) -> int:
    return int(text.replace(",", ""))

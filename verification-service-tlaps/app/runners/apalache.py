"""Runner for Apalache, the symbolic (SMT-based) model checker for TLA+.

Unlike TLC, Apalache does not enumerate states. It translates the spec and a
bounded number of steps into logic formulas and asks the Z3 solver whether a
property can be violated. That makes two things possible that TLC can't do:

  * checking specs whose state space is too large to enumerate, and
  * proving an *inductive invariant*, which holds for executions of any length
    without enumerating the states:
        1. Init => IndInv                 --init=Init    --inv=IndInv --length=0
        2. IndInv /\\ Next => IndInv'      --init=IndInv  --inv=IndInv --length=1
        3. IndInv => Safety               --init=IndInv  --inv=Safety --length=0

Apalache needs type annotations in the spec (`\\* @type: Int;`), and options
such as --init and --inv are given per job instead of in a .cfg file.
"""

import json
import re
from pathlib import Path
from typing import Any

from ..models import ApalacheCommand, ApalacheOptions, Job, JobResult, JobStatus, TraceState
from ..sandbox import Sandbox, ToolPaths
from .base import RunOutcome

# Apalache exit codes.
EXIT_OK = 0
EXIT_VIOLATION = 12   # counterexample found: invariant, temporal property or deadlock
EXIT_TYPE_ERROR = 120
EXIT_ERROR = 255      # parse error, configuration error, missing type annotation, ...

# Every log message ends with its level and time, e.g. "Found a deadlock.   E@11:30:02.571".
# A message can span several lines; only its last line has the stamp.
STAMP_RE = re.compile(r"\s+([IWE])@\d\d:\d\d:\d\d\.\d+$")
LENGTH_RE = re.compile(r"Checker reports no error up to computation length (\d+)")
VIOLATED_RE = re.compile(r"State (\d+): state invariant (\d+) violated")


class ApalacheRunner:
    name = "apalache"

    def __init__(self, sandbox: Sandbox, jar: str, java_bin: str = "java"):
        """`jar` and `java_bin` are paths as seen inside the sandbox."""
        self.sandbox = sandbox
        self.jar = jar
        self.java_bin = java_bin

    def available(self) -> bool:
        return self.sandbox.available()

    def command(self, spec: str, config: str | None, options: ApalacheOptions, paths: ToolPaths) -> list[str]:
        cmd = [
            self.java_bin,
            # Half of the memory limit for Java; the Z3 solver needs the rest.
            "-XX:MaxRAMPercentage=50",
            # Give memory back regularly, so Java and Z3 don't compete (as in apalache-mc).
            "-XX:+UseG1GC", "-XX:G1PeriodicGCInterval=600000", "-XX:+G1PeriodicGCInvokesConcurrent",
            # Apalache unpacks the Z3 library and the standard modules here.
            f"-Djava.io.tmpdir={paths.scratch}",
            "-jar", self.jar,
            options.command.value,
            f"--out-dir={paths.scratch}/apalache-out",
            # Counterexamples (violation.itf.json) are written here.
            f"--run-dir={paths.out}/apalache",
        ]
        if options.command == ApalacheCommand.check:
            if config:
                cmd.append(f"--config={config}")
            for name in ("init", "next", "cinit", "length"):
                value = getattr(options, name)
                if value is not None:
                    cmd.append(f"--{name}={value}")
            if options.inv:
                cmd.append(f"--inv={','.join(options.inv)}")
            if options.temporal:
                cmd.append(f"--temporal={','.join(options.temporal)}")
            if options.no_deadlock:
                cmd.append("--no-deadlock")
        cmd.append(spec)
        return cmd

    def run(self, job: Job, spec_dir: Path, work_dir: Path, log_path: Path) -> RunOutcome:
        options = job.apalache or ApalacheOptions()
        work_dir.mkdir(parents=True, exist_ok=True)
        cmd = self.command(job.spec, job.config, options, self.sandbox.paths(spec_dir, work_dir))
        with log_path.open("w") as log:
            exec_result = self.sandbox.execute(job.id, cmd, spec_dir, work_dir, log, job.timeout_s)

        if exec_result.timed_out:
            return RunOutcome(
                JobStatus.timeout,
                JobResult(summary=f"Apalache did not finish within {job.timeout_s} seconds"),
            )
        if exec_result.out_of_memory:
            return RunOutcome(
                JobStatus.error,
                JobResult(summary="Apalache ran out of memory and was stopped", exit_code=exec_result.exit_code),
            )
        output = log_path.read_text(errors="replace")
        # Show file names the way the client uploaded them, not the server's or container's paths.
        for folder in (str(spec_dir.resolve()), self.sandbox.paths(spec_dir, work_dir).spec):
            output = output.replace(f"{folder}/", "")
        if job.config and options.command == ApalacheCommand.check:
            # Properties named in the .cfg are checked too: know their names for the result.
            cfg = (spec_dir / job.config).read_text(errors="replace")
            options = options.model_copy(update={
                "inv": _merge(options.inv, cfg_names(cfg, {"INVARIANT", "INVARIANTS"})),
                "temporal": _merge(options.temporal, cfg_names(cfg, {"PROPERTY", "PROPERTIES"})),
            })
        return parse_result(
            exec_result.exit_code, output, work_dir / "apalache" / "violation.itf.json", options
        )


def parse_result(exit_code: int, output: str, trace_file: Path, options: ApalacheOptions) -> RunOutcome:
    """Turn Apalache's exit code and output into a structured result."""
    result = JobResult(summary="", exit_code=exit_code)
    errors = _error_messages(output)

    if exit_code == EXIT_OK:
        if options.command == ApalacheCommand.typecheck:
            result.summary = "Type check passed."
        elif m := LENGTH_RE.search(output):
            # Apalache only looks at executions up to this length.
            result.depth = int(m.group(1))
            result.summary = f"No error found in executions of up to {_steps(result.depth)}."
            if "All executions are shorter than the provided bound" in output:
                result.summary += " All executions are shorter than that."
        else:
            result.summary = "No error found."
        return RunOutcome(JobStatus.passed, result)

    if exit_code == EXIT_VIOLATION:
        if "Found a deadlock" in output:
            result.violation = "deadlock"
            result.summary = "Deadlock reached"
        else:
            # Apalache reports invariants and temporal properties the same way
            # ("state invariant N violated"), so the name is only known when one was given.
            names = options.inv + options.temporal
            result.violation = "property" if options.temporal and not options.inv else "invariant"
            if len(names) == 1:
                result.property = names[0]
                kind = "Temporal property" if options.temporal else "Invariant"
                result.summary = f"{kind} {names[0]} is violated"
            elif options.temporal and options.inv:
                result.summary = "An invariant or temporal property is violated"
            else:
                result.summary = "An invariant is violated"
            if m := VIOLATED_RE.search(output):
                result.summary += f" after {_steps(int(m.group(1)))}"
        result.trace = read_itf_trace(trace_file)
        return RunOutcome(JobStatus.failed, result)

    result.details = "\n".join(errors) or None
    if exit_code == EXIT_TYPE_ERROR:
        result.summary = "Type error in the TLA+ spec"
    elif any("Parsing error" in e for e in errors):
        result.summary = "Could not parse the TLA+ spec"
    elif any("type input error" in e for e in errors):
        result.summary = "Missing or wrong type annotation (Apalache needs `\\* @type: ...;`)"
    elif any("Configuration error" in e for e in errors):
        result.summary = "Configuration error"
    else:
        result.summary = f"Apalache exited with code {exit_code}"
        result.details = result.details or _last_lines(output)
    return RunOutcome(JobStatus.error, result)


def read_itf_trace(trace_file: Path) -> list[TraceState]:
    """Read a counterexample in Apalache's ITF format.

    Format: {"vars": ["x", ...], "states": [{"#meta": {"index": 0}, "x": <value>, ...}, ...]}
    (https://apalache-mc.org/docs/adr/015adr-trace.html)

    ITF does not say which action led to a state, so `action` stays empty.
    States are numbered from 1, like in TLC results.
    """
    if not trace_file.is_file():
        return []
    data = json.loads(trace_file.read_text())
    # "__..." variables are Apalache's own bookkeeping for temporal properties.
    names = [v for v in data.get("vars", []) if not v.startswith("__")]
    return [
        TraceState(
            index=position + 1,
            variables={name: itf_value(state[name]) for name in names if name in state},
        )
        for position, state in enumerate(data["states"])
    ]


def itf_value(value: Any) -> Any:
    """Convert an ITF value to plain JSON, in the same shape TLC's JSON traces use:
    sets, tuples and sequences become lists; functions and records become objects."""
    if isinstance(value, list):
        return [itf_value(v) for v in value]
    if not isinstance(value, dict):
        return value  # string, boolean, small integer
    if "#bigint" in value:
        return int(value["#bigint"])
    if "#set" in value:
        return [itf_value(v) for v in value["#set"]]
    if "#tup" in value:
        return [itf_value(v) for v in value["#tup"]]
    if "#map" in value:
        return {_key_text(itf_value(k)): itf_value(v) for k, v in value["#map"]}
    if "#unserializable" in value:
        return value["#unserializable"]
    return {k: itf_value(v) for k, v in value.items()}  # record


def _key_text(key: Any) -> str:
    """JSON object keys must be strings: write other keys as TLA+ text, e.g. "<<a, 1>>"."""
    if isinstance(key, str):
        return key
    if isinstance(key, bool):
        return "TRUE" if key else "FALSE"
    if isinstance(key, list):
        return "<<" + ", ".join(_key_text(k) for k in key) + ">>"
    if isinstance(key, dict):
        return "[" + ", ".join(f"{k} |-> {_key_text(v)}" for k, v in key.items()) + "]"
    return str(key)


# Section keywords of a TLC model config file.
CFG_KEYWORDS = {
    "SPECIFICATION", "INIT", "NEXT", "INVARIANT", "INVARIANTS", "PROPERTY", "PROPERTIES",
    "CONSTANT", "CONSTANTS", "CONSTRAINT", "CONSTRAINTS", "ACTION_CONSTRAINT", "ACTION_CONSTRAINTS",
    "SYMMETRY", "VIEW", "ALIAS", "POSTCONDITION", "CHECK_DEADLOCK",
}


def cfg_names(cfg: str, keywords: set[str]) -> list[str]:
    """Names listed under the given keywords of a TLC config, e.g. {"INVARIANT", "INVARIANTS"}."""
    cfg = re.sub(r"\(\*.*?\*\)", " ", cfg, flags=re.DOTALL)  # (* block comments *)
    cfg = re.sub(r"\\\*.*", " ", cfg)                        # \* line comments
    names, collecting = [], False
    for word in cfg.split():
        if word in CFG_KEYWORDS:
            collecting = word in keywords
        elif collecting:
            names.append(word)
    return names


def _steps(count: int) -> str:
    return "1 step" if count == 1 else f"{count} steps"


def _merge(first: list[str], second: list[str]) -> list[str]:
    return first + [name for name in second if name not in first]


def _error_messages(output: str) -> list[str]:
    """The messages Apalache logged at error level, without their time stamps."""
    errors: list[str] = []
    message: list[str] = []
    for line in output.splitlines():
        m = STAMP_RE.search(line)
        message.append(line[: m.start()] if m else line)
        if m:
            text = "\n".join(l for l in message if l.strip()).strip()
            if m.group(1) == "E" and text and text not in errors:
                errors.append(text)
            message = []
    return errors


def _last_lines(output: str, count: int = 15) -> str | None:
    lines = [l for l in output.splitlines() if l.strip()]
    return "\n".join(lines[-count:]) or None

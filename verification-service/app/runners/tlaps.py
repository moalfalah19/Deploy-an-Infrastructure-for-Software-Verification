"""Runner for TLAPS, the TLA+ proof system.

TLC and Apalache check a model: a spec with fixed constants (e.g. 3 nodes).
TLAPS checks a *proof* written in the spec itself, and a proof holds for all
values of the constants. The proof manager `tlapm` splits each proof into
small claims called *obligations* and hands each one to automatic provers
(SMT/Z3, Zenon, Isabelle, and LS4 for temporal logic) until one proves it.

The runner always uses --strict. Without it, tlapm reports "All obligations
proved" and exits with 0 even when proof steps have no proof at all.
--toolbox 0 0 makes tlapm print a machine-readable message for every obligation:

    @!!BEGIN
    @!!type:obligation
    @!!id:6
    @!!loc:17:3:17:5          (start line:col, end line:col)
    @!!status:failed          (to be proved, being proved, proved, trivial, failed)
    @!!prover:zenon
    @!!reason:false           (false: could not prove it; timeout)
    @!!obl:
    ASSUME ... PROVE ...
    @!!END

An obligation can get several messages, one per prover tried; the last one is
its final status.
"""

import re
from pathlib import Path

from ..models import (
    FailedObligation,
    IncompleteStep,
    Job,
    JobResult,
    JobStatus,
    ProofResult,
    ProverAttempt,
    TLAPSOptions,
)
from ..sandbox import Sandbox, ToolPaths
from .base import RunOutcome

# tlapm exit codes with --strict.
EXIT_OK = 0
EXIT_FAILED = 10      # some obligations could not be proved
EXIT_INCOMPLETE = 11  # proof steps without a proof (missing or OMITTED)
EXIT_ERROR = 3        # parse error, unknown module, ...

MESSAGE_RE = re.compile(r"^@!!BEGIN\n(.*?)^@!!END$", re.MULTILINE | re.DOTALL)
INCOMPLETE_RE = re.compile(
    r'^(Missing|Omitted) proof at File "(?:\./)?([^"]+)", line (\d+), characters? (\d+)(?:-(\d+))?',
    re.MULTILINE,
)
PROVED = {"proved", "trivial"}
MAX_OBLIGATION_TEXT = 2000
MAX_DETAIL_LINES = 30


class TLAPSRunner:
    name = "tlaps"

    def __init__(self, sandbox: Sandbox, tlapm: str, community_dir: str, threads: int | None = None):
        """`tlapm` and `community_dir` are paths as seen inside the sandbox."""
        self.sandbox = sandbox
        self.tlapm = tlapm
        self.community_dir = community_dir
        self.threads = threads

    def available(self) -> bool:
        return self.sandbox.available()

    def command(self, spec: str, options: TLAPSOptions, paths: ToolPaths) -> list[str]:
        cmd = [
            self.tlapm,
            "--strict",
            "--toolbox", "0", "0",
            # tlapm's cache of proved obligations; the spec folder is read-only.
            "--cache-dir", f"{paths.scratch}/tlapm-cache",
            # The Community Modules (SequencesExt, Functions, ...).
            "-I", self.community_dir,
        ]
        if self.threads:
            cmd += ["--threads", str(self.threads)]
        if options.stretch is not None:
            cmd += ["--stretch", f"{options.stretch:g}"]
        cmd.append(spec)
        return cmd

    def run(self, job: Job, spec_dir: Path, work_dir: Path, log_path: Path) -> RunOutcome:
        options = job.tlaps or TLAPSOptions()
        work_dir.mkdir(parents=True, exist_ok=True)
        cmd = self.command(job.spec, options, self.sandbox.paths(spec_dir, work_dir))
        with log_path.open("w") as log:
            exec_result = self.sandbox.execute(job.id, cmd, spec_dir, work_dir, log, job.timeout_s)
        output = log_path.read_text(errors="replace")

        if exec_result.timed_out:
            proof = parse_proof(output, job.spec)
            summary = f"TLAPS did not finish within {job.timeout_s} seconds"
            if proof.obligations:
                summary += f" ({proof.proved} of {proof.obligations} obligations proved by then)"
            return RunOutcome(JobStatus.timeout, JobResult(summary=summary, proof=proof))
        if exec_result.out_of_memory:
            return RunOutcome(
                JobStatus.error,
                JobResult(summary="TLAPS ran out of memory and was stopped", exit_code=exec_result.exit_code),
            )
        return parse_result(exec_result.exit_code, output, job.spec)


def parse_result(exit_code: int, output: str, spec: str) -> RunOutcome:
    """Turn tlapm's exit code and output into a structured result."""
    proof = parse_proof(output, spec)
    result = JobResult(summary="", exit_code=exit_code, proof=proof)

    if exit_code == EXIT_OK:
        if proof.obligations == 0:
            result.summary = "No proof obligations: the module has no proofs to check."
        else:
            result.summary = f"All {_obligations(proof.obligations)} proved."
        return RunOutcome(JobStatus.passed, result)

    if exit_code in (EXIT_FAILED, EXIT_INCOMPLETE) or proof.failed or proof.incomplete_steps:
        parts = []
        if proof.failed:
            parts.append(f"{proof.failed} of {_obligations(proof.obligations)} could not be proved")
        if proof.incomplete_steps:
            missing = sum(1 for s in proof.incomplete_steps if s.kind == "missing")
            omitted = len(proof.incomplete_steps) - missing
            counts = [f"{n} {kind}" for n, kind in ((missing, "missing"), (omitted, "omitted")) if n]
            parts.append(f"the proof is incomplete: {' and '.join(counts)} proof step(s)")
        result.violation = "proof" if proof.failed else "incomplete"
        result.summary = "; ".join(parts).capitalize() + "."
        return RunOutcome(JobStatus.failed, result)

    # The proof was never checked: no obligation counts to report.
    result.proof = None
    details = _error_lines(output)
    result.details = "\n".join(details) or None
    if any("Could not parse" in line for line in details):
        result.summary = "Could not parse the TLA+ spec"
    elif any("Unknown module" in line for line in details):
        result.summary = "Could not find a module the spec uses"
    else:
        result.summary = f"TLAPS exited with code {exit_code}"
    return RunOutcome(JobStatus.error, result)


def parse_proof(output: str, spec: str) -> ProofResult:
    """Collect the obligations and proof steps from tlapm's toolbox messages."""
    obligations: dict[str, dict] = {}
    total = None
    for message in toolbox_messages(output):
        if message.get("type") == "obligationsnumber":
            total = int(message.get("count", 0))
        if message.get("type") != "obligation" or "id" not in message:
            continue
        o = obligations.setdefault(message["id"], {"attempts": []})
        o["loc"] = message.get("loc", o.get("loc"))
        o["status"] = message.get("status", o.get("status"))
        if "obl" in message:
            o["obl"] = message["obl"]
        if message.get("status") in PROVED | {"failed"} and "prover" in message:
            o["attempts"].append(ProverAttempt(prover=message["prover"], reason=message.get("reason")))

    failed = [o for o in obligations.values() if o["status"] == "failed"]
    return ProofResult(
        obligations=total if total is not None else len(obligations),
        proved=sum(1 for o in obligations.values() if o["status"] in PROVED),
        failed=len(failed),
        failed_obligations=[
            FailedObligation(
                location=_location(spec, o["loc"]),
                obligation=_shorten(o.get("obl")),
                attempts=o["attempts"],
            )
            for o in failed
        ],
        incomplete_steps=[
            IncompleteStep(
                kind=kind.lower(),
                location=f"{file} line {line}, col {start}" + (f" to col {end}" if end else ""),
            )
            for kind, file, line, start, end in INCOMPLETE_RE.findall(output)
        ],
    )


def toolbox_messages(output: str) -> list[dict[str, str]]:
    """Parse tlapm's @!!BEGIN ... @!!END messages into dictionaries."""
    messages = []
    for block in MESSAGE_RE.findall(output):
        message: dict[str, str] = {}
        lines = block.splitlines()
        for i, line in enumerate(lines):
            if line.startswith("@!!obl:"):
                # The obligation text runs to the end of the message.
                message["obl"] = "\n".join(lines[i + 1:]).strip()
                break
            if line.startswith("@!!") and ":" in line:
                key, value = line[3:].split(":", 1)
                message[key] = value
        messages.append(message)
    return messages


def _location(spec: str, loc: str | None) -> str:
    """'17:3:17:5' -> 'Spec.tla line 17, col 3 to line 17, col 5'."""
    try:
        line1, col1, line2, col2 = loc.split(":")
    except (AttributeError, ValueError):
        return spec
    return f"{spec} line {line1}, col {col1} to line {line2}, col {col2}"


def _obligations(count: int) -> str:
    return "1 proof obligation" if count == 1 else f"{count} proof obligations"


def _shorten(text: str | None) -> str | None:
    if text and len(text) > MAX_OBLIGATION_TEXT:
        return text[:MAX_OBLIGATION_TEXT] + "\n..."
    return text


def _error_lines(output: str) -> list[str]:
    """The useful lines of a tlapm error, without its OCaml stack trace."""
    output = MESSAGE_RE.sub("", output)
    lines: list[str] = []
    for line in output.splitlines():
        line = line.strip()
        if (
            not line
            or line.startswith(("(*", "\\*", "Raised at", "Called from", "Re-raised at"))
            or "tlapm ending abnormally" in line
            or line == 'File "<unknown>":'
        ):
            continue
        line = line.replace('"./', '"')
        if line not in lines:
            lines.append(line)
    return lines[:MAX_DETAIL_LINES]

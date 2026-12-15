"""API data models (what clients send and receive)."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, computed_field


class Tool(str, Enum):
    tlc = "tlc"            # explicit-state model checker for TLA+
    apalache = "apalache"  # symbolic (SMT-based) model checker for TLA+
    tlaps = "tlaps"        # proof system for TLA+: checks proofs written in the spec
    # Quint and Lean can be added here later.


class ApalacheCommand(str, Enum):
    check = "check"          # bounded model checking
    typecheck = "typecheck"  # only check the type annotations


class ApalacheOptions(BaseModel):
    """Options for an Apalache job. They become `apalache-mc` command-line options."""

    command: ApalacheCommand = ApalacheCommand.check
    init: str | None = Field(None, description="Operator that initializes the variables (default Init)")
    next: str | None = Field(None, description="Transition operator (default Next)")
    inv: list[str] = Field([], description="Invariants to check")
    temporal: list[str] = Field([], description="Temporal properties to check")
    cinit: str | None = Field(None, description="Operator that initializes the CONSTANTS")
    length: int | None = Field(None, description="Maximal number of Next steps (default 10)")
    no_deadlock: bool = Field(False, description="Do not check for deadlocks")


class TLAPSOptions(BaseModel):
    """Options for a TLAPS job. They become `tlapm` command-line options."""

    stretch: float | None = Field(
        None, description="Multiply the provers' time limits by this factor (tlapm --stretch)"
    )


class JobStatus(str, Enum):
    queued = "queued"    # accepted, waiting for a free slot
    running = "running"
    passed = "passed"    # verification succeeded
    failed = "failed"    # a property was violated, or a proof did not go through
    error = "error"      # the job could not be checked (parse error, bad input, crash)
    timeout = "timeout"  # took longer than the job's time limit

    @property
    def finished(self) -> bool:
        return self not in (JobStatus.queued, JobStatus.running)


class TraceState(BaseModel):
    """One state of a counterexample."""

    index: int
    action: str | None = Field(None, description="Action that led to this state, e.g. 'Next'")
    location: str | None = Field(None, description="Where the action is defined in the spec")
    variables: dict[str, Any]


class ProverAttempt(BaseModel):
    prover: str = Field(description="e.g. smt, zenon, isabelle, ls4")
    reason: str | None = Field(None, description="Why it failed: false (could not prove it) or timeout")


class FailedObligation(BaseModel):
    """A proof step that no prover could prove."""

    location: str = Field(description="Where the step is, e.g. 'Spec.tla line 17, col 3 to line 17, col 5'")
    obligation: str | None = Field(None, description="What had to be proved, as TLAPS printed it")
    attempts: list[ProverAttempt] = []


class IncompleteStep(BaseModel):
    """A proof step without a proof."""

    kind: str = Field(description="missing (no proof written) or omitted (marked OMITTED)")
    location: str


class ProofResult(BaseModel):
    """Result of checking proofs with TLAPS."""

    obligations: int = Field(description="Number of proof obligations: the small claims a proof is split into")
    proved: int
    failed: int
    failed_obligations: list[FailedObligation] = []
    incomplete_steps: list[IncompleteStep] = []


class JobResult(BaseModel):
    summary: str
    violation: str | None = Field(
        None,
        description=(
            "Kind of violation: invariant, deadlock, property, assumption, assert; "
            "for TLAPS: proof (a step could not be proved) or incomplete (steps have no proof)"
        ),
    )
    property: str | None = Field(None, description="Name of the violated property, if known")
    details: str | None = Field(None, description="Extra error text, e.g. a parse error")
    trace: list[TraceState] = []
    proof: ProofResult | None = Field(None, description="Set for TLAPS jobs")
    states_generated: int | None = None
    distinct_states: int | None = None
    depth: int | None = Field(
        None, description="TLC: depth of the state graph search. Apalache: number of steps checked"
    )
    exit_code: int | None = None


class Job(BaseModel):
    id: str
    tool: Tool
    status: JobStatus
    spec: str = Field(description="Main module file, e.g. Counter.tla")
    config: str | None = Field(None, description="Model config file, e.g. Counter.cfg")
    apalache: ApalacheOptions | None = Field(None, description="Set for Apalache jobs")
    tlaps: TLAPSOptions | None = Field(None, description="Set for TLAPS jobs")
    timeout_s: int
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: JobResult | None = None

    @computed_field
    @property
    def duration_s(self) -> float | None:
        if self.started_at and self.finished_at:
            return (self.finished_at - self.started_at).total_seconds()
        return None

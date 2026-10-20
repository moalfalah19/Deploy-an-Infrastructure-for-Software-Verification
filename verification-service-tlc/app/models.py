"""API data models (what clients send and receive)."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, computed_field


class Tool(str, Enum):
    tlc = "tlc"  # TLA+ model checker. Quint, Lean and Isabelle can be added here later.


class JobStatus(str, Enum):
    queued = "queued"    # accepted, waiting for a free slot
    running = "running"
    passed = "passed"    # verification succeeded
    failed = "failed"    # the spec/proof is wrong: a property was violated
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


class JobResult(BaseModel):
    summary: str
    violation: str | None = Field(
        None, description="Kind of violation: invariant, deadlock, property, assumption, assert"
    )
    property: str | None = Field(None, description="Name of the violated property, if known")
    details: str | None = Field(None, description="Extra error text, e.g. a parse error")
    trace: list[TraceState] = []
    states_generated: int | None = None
    distinct_states: int | None = None
    depth: int | None = None
    exit_code: int | None = None


class Job(BaseModel):
    id: str
    tool: Tool
    status: JobStatus
    spec: str = Field(description="Main module file, e.g. Counter.tla")
    config: str = Field(description="Model config file, e.g. Counter.cfg")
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

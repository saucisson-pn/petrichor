"""Run records: the asynchronous run lifecycle of a check (spec §5, §12.5).

A run is frozen on purpose: state transitions replace the whole record
(``model_copy(update=...)``), so a reader never observes a torn state such
as ``status="done"`` with ``output=None``. The archive fields of spec §12.5
are always present: ``timeout_seconds``, ``tool_version`` and
``input_hash`` are known when the run is created; ``command`` and
``measured_seconds`` (the wall-clock tool time, measured around the runner
call, never estimated) are filled when the run reaches a terminal state.

Pure domain, no I/O (ADR-0002): the store that persists run records is a
later, infrastructure concern.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from petrichor.models.checks import (
    CheckFamilyName,
    Fairness,
    KindPattern,
    RunErrorKind,
    RunId,
    RunKey,
    RunStatus,
    SessionId,
    ToolVersion,
)
from petrichor.models.petri_canonical import JsonValue, ModelId
from petrichor.models.triage import NonVacuityGuard, QuestionTriage

TERMINAL_RUN_STATUSES: frozenset[RunStatus] = frozenset({"done", "error"})
"""The states from which a run never transitions again (spec §5)."""

class RunError(BaseModel):
    """The explicit error of a failed run: a kind and a detail, never a verdict."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: RunErrorKind
    detail: str = Field(min_length=1)

class RunRecord(BaseModel):
    """One asynchronous run as stored and served (spec §5, §6, §12.5)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: RunId
    status: RunStatus
    family: CheckFamilyName
    kind: KindPattern
    formula: str = Field(min_length=1)
    model_id: ModelId
    input_hash: RunKey
    timeout_seconds: int = Field(gt=0)
    tool_version: ToolVersion
    command: tuple[str, ...] | None = None
    measured_seconds: float | None = Field(default=None, ge=0)
    output: dict[str, JsonValue] | None = None
    error: RunError | None = None
    engine_qualified: bool | None = None
    """Whether the engine that produced the output is qualified for the family
    (spec §17.5); None while the run is not done or no lookup is wired."""
    triage: QuestionTriage
    """The static/MC triage of the question, with its justification (spec §14.2);
    a degraded question displays it here, never silently."""
    non_vacuity: NonVacuityGuard | None = None
    """The non-vacuity guard chip of the question (spec §14.4)."""
    session_id: SessionId | None = None
    """The session this run is charged to (spec §12.4); None for a session-less
    run, accounted against the global bucket."""
    fairness: Fairness = "none"
    """The fairness parameter of the run (spec §14.7); each parameter set is a
    distinct run, billed as such."""
    semantics: Literal["tool-specific"] | None = None
    """``tool-specific`` when the run carries a fairness parameter no wired tool
    supports natively (spec §17.5); such runs are never inter-tool comparable."""

def is_terminal(*, run: RunRecord) -> bool:
    """Whether the run has reached a terminal state (done or error)."""
    return run.status in TERMINAL_RUN_STATUSES

"""Check domain: families, patterns, questions and run identifiers (spec §5, §12.1).

One endpoint per check family, never polymorphic: a ``kind`` pattern must
belong to the family of the endpoint, otherwise the request is rejected,
never reinterpreted (spec §12.1; the typed 422 problem of RB-17 renders the
rejection as ``pattern_not_in_family``). The patterns per family are the
closed sets of the HAZOP catalogue (spec §14.1)
mapped to the MCC examinations (spec §17.3).

Pure domain, no I/O (ADR-0002): no store, no clock, no logging; the services
layer composes these types. Engine outputs are carried as opaque JSON:
under the verdict lock (spec §19.4) only ``petrichor.services.engine``
produces verdict values, and that lock is enforced mechanically by the
RB-17 guard test.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal, NewType, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from petrichor.models.petri_canonical import HASH_PREFIX, JsonValue, ModelId

type CheckFamilyName = Literal[
    "reachability", "safety", "liveness", "recovery", "deadlock", "structural"
]
"""The six check families of spec §12.1; one endpoint per family."""

type VerdictCode = Literal["satisfied", "violated", "unknown"]
"""The closed contract-facing verdict vocabulary (spec §16, §19.4).

The engine's internal verdict values are produced only by
``petrichor.services.engine`` under the verdict lock; runs carry engine
outputs as opaque JSON, and this vocabulary is the one a narration or a
clause may carry.
"""

type RunStatus = Literal["running", "done", "error"]
"""The lifecycle states of an asynchronous run (spec §5: polling only)."""

type RunErrorKind = Literal["engine_error", "timeout"]
"""The explicit failure kinds of a run, never a default verdict (spec §14.2)."""

type Fairness = Literal["none", "weak", "strong"]
"""The closed set of fairness parameters of a liveness run (spec §12.3, §14.7)."""

RunId = NewType("RunId", str)
"""A run identifier, e.g. ``run_7c2a9f``."""

SessionId = NewType("SessionId", str)
"""A session identifier, e.g. ``ses_7c2a9f``."""

RunKey = NewType("RunKey", str)
"""The idempotence key of a run: the hash of (model, question), ``sha256:<hex>``."""

KindPattern = NewType("KindPattern", str)
"""A check pattern kind, e.g. ``safety.invariant``; validated against FAMILY_PATTERNS."""

ToolVersion = NewType("ToolVersion", str)
"""The pinned version of the tool that executed a run (spec §12.5)."""

SESSION_ID_PREFIX = "ses_"
SESSION_ID_HEX_DIGITS = 6
RUN_ID_PREFIX = "run_"
RUN_ID_HEX_DIGITS = 6

FAMILY_PATTERNS: dict[CheckFamilyName, frozenset[str]] = {
    "reachability": frozenset({"reachability.ef", "reachability.fireability"}),
    "safety": frozenset({"safety.invariant", "safety.conservation", "safety.state_invariant"}),
    "liveness": frozenset(
        {"liveness.unconditional", "liveness.conditional", "liveness.conditional_disj"}
    ),
    "recovery": frozenset({"recovery.unconditional"}),
    "deadlock": frozenset({"deadlock"}),
    "structural": frozenset(
        {"structural.precondition", "structural.producer", "structural.unique_producer"}
    ),
}
"""The closed set of accepted ``kind`` patterns per family (spec §14.1, §17.3)."""


def new_session_id(*, random_hex: str) -> SessionId:
    """A session identifier from random hex, truncated to the fixed width."""
    return SessionId(f"{SESSION_ID_PREFIX}{random_hex[:SESSION_ID_HEX_DIGITS]}")


def new_run_id(*, random_hex: str) -> RunId:
    """A run identifier from random hex, truncated to the fixed width."""
    return RunId(f"{RUN_ID_PREFIX}{random_hex[:RUN_ID_HEX_DIGITS]}")


class OutOfFamilyError(ValueError):
    """An out-of-family ``kind`` pattern (spec §12.1): the question is rejected.

    Raised by the `CheckQuestion` validator and carried inside the validation
    error context: the web layer maps it to the typed 422 problem
    ``pattern_not_in_family`` (RB-17) through this typed signal, never by
    matching the message text, and never reinterprets the pattern.
    """


class CheckQuestion(BaseModel):
    """The formal question handed to a runner; the family fixes the endpoint.

    The anti-polymorphism invariant of spec §12.1 is baked into the type: a
    ``kind`` outside the family is a validation error, never reinterpreted.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    family: CheckFamilyName
    kind: KindPattern = Field(min_length=1)
    formula: str = Field(min_length=1)
    parameters: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def kind_belongs_to_family(self) -> Self:
        """Reject an out-of-family pattern (spec §12.1), never reinterpret it."""
        if self.kind not in FAMILY_PATTERNS[self.family]:
            raise OutOfFamilyError(
                f"Pattern {self.kind!r} is outside family {self.family!r} (spec §12.1):"
                " the question is rejected, never reinterpreted."
            )
        return self


class CheckCompleted(BaseModel):
    """A runner outcome carrying the normalized engine output as opaque JSON."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    outcome: Literal["completed"] = "completed"
    output: dict[str, JsonValue]
    command: tuple[str, ...]
    """The tool command that produced this output, archived with the run (spec §12.5)."""


class CheckFailed(BaseModel):
    """An explicit runner failure: engine error or timeout, with a detail."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    outcome: Literal["failed"] = "failed"
    kind: RunErrorKind
    detail: str = Field(min_length=1)
    command: tuple[str, ...]
    """The tool command that was attempted, archived with the run (spec §12.5)."""


type CheckOutcome = CheckCompleted | CheckFailed
"""Discriminated union of the runner outcomes (discriminator: ``outcome``)."""


def canonical_question_json(*, question: CheckQuestion) -> str:
    """The deterministic JSON serialization of a question (sorted keys, compact)."""
    payload = question.model_dump(mode="json")
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def run_key(*, model_id: ModelId, question: CheckQuestion) -> RunKey:
    """The idempotence key of a run: the hash of (model, question) (spec §5)."""
    material = f"{model_id}\n{canonical_question_json(question=question)}"
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return RunKey(f"{HASH_PREFIX}{digest}")

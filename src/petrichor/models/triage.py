"""Static/MC triage of check questions and non-vacuity guards (spec §14.2, §14.4).

Every question carries a triage ``static | mc | degraded`` with a
justification, computed from its pattern family and the current capacity of
the embedded engine (spec §14.2): a question is static only when it reduces
to a linear invariant, a conservation equation or a local structural
property, and only while the engine's capacity covers the model. When the
static proof cannot be found, the question is explicitly demoted to a
model-checked run, never silently decided (spec §14.2).

The codes are English from day one (rebuild plan RB-16): a deliberate
divergence from the original's French ``statique | MC | dégradé``.
"""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from petrichor.models.checks import CheckFamilyName, CheckQuestion, KindPattern, ToolVersion
from petrichor.models.petri_canonical import CanonicalModel, JsonValue

type TriageKind = Literal["static", "mc", "degraded"]
"""The triage of a question: static, model-checked, or explicitly degraded."""

STATIC_KINDS: frozenset[str] = frozenset(
    {
        "safety.invariant",
        "safety.conservation",
        "safety.state_invariant",
        "structural.precondition",
        "structural.producer",
        "structural.unique_producer",
    }
)
"""The patterns reducible to the three static targets of spec §14.2."""

STATIC_TOOL_VERSION = ToolVersion("mini-engine")
"""The tool version archived for runs resolved by the embedded static engine."""

class CapacityReport(BaseModel):
    """The current capacity of the embedded engine over one model (plain data)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    place_count: int = Field(ge=0)
    max_places_for_invariants: int = Field(gt=0)
    state_count: int | None = Field(default=None, ge=1)
    """The reachable state count, or None when the net is beyond the state cap."""
    max_states: int = Field(gt=0)

    @property
    def within_invariant_capacity(self) -> bool:
        """Whether the invariant enumeration covers the model's places."""
        return self.place_count <= self.max_places_for_invariants

    @property
    def within_state_capacity(self) -> bool:
        """Whether the reachability graph fits the state cap."""
        return self.state_count is not None

    @property
    def within_static_capacity(self) -> bool:
        """Whether the embedded engine can decide a static question on this model."""
        return self.within_invariant_capacity and self.within_state_capacity

class QuestionTriage(BaseModel):
    """The triage of one question, with the justification the front displays."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: TriageKind
    justification: str = Field(min_length=1)

def triage_question(*, kind: KindPattern, capacity: CapacityReport | None) -> QuestionTriage:
    """Compute the triage of a question from its pattern and the current capacity.

    Spec §14.2: static only for the three static targets, and only within
    capacity; a static pattern beyond capacity is explicitly degraded with
    the reason ``no static proof found`` - the failure of a heuristic is
    never read as a verdict.
    """
    if kind not in STATIC_KINDS:
        return QuestionTriage(
            kind="mc",
            justification=(
                f"Pattern {kind!r} is outside the three statically decidable targets"
                " (linear invariant, conservation equation, local structural property):"
                " model-checked run (spec §14.2)."
            ),
        )
    if capacity is None:
        return QuestionTriage(
            kind="degraded",
            justification=(
                "Current capacity unknown (no probe wired): no static proof found,"
                " question demoted to a model-checked run (spec §14.2)."
            ),
        )
    if not capacity.within_static_capacity:
        states = "beyond cap" if capacity.state_count is None else f"{capacity.state_count} states"
        return QuestionTriage(
            kind="degraded",
            justification=(
                f"No static proof found: {capacity.place_count} places"
                f" (invariant cap {capacity.max_places_for_invariants}), {states}"
                f" (cap {capacity.max_states}) - question demoted to a model-checked"
                " run (spec §14.2)."
            ),
        )
    return QuestionTriage(
        kind="static",
        justification=(
            f"Reducible to a linear invariant / a conservation (spec §14.2), decidable by"
            f" the mini-engine: {capacity.place_count} places within the invariant cap"
            f" {capacity.max_places_for_invariants}, {capacity.state_count} states within"
            f" the state cap {capacity.max_states}."
        ),
    )

type GuardKind = Literal["ef_phi", "ag_psi"]
"""The non-vacuity guard of a question: ``EF phi`` or ``AG psi`` (spec §14.4)."""

type NonVacuityStatus = Literal["ok", "vacuous", "not_applicable"]
"""The guard status: satisfied, vacuous, or no guard for the question."""

class NonVacuityGuard(BaseModel):
    """The non-vacuity chip of one question (spec §14.4).

    For ``EF phi`` the guard is ok when the initial marking does not already
    satisfy phi; for ``AG psi`` when it does not violate psi. A vacuous
    guard means the property says nothing about this model: no verdict is
    rendered on a mute property.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    guard: GuardKind | None = None
    status: NonVacuityStatus
    detail: str = Field(min_length=1)

class StaticUndecidableError(Exception):
    """The embedded engine cannot decide the question statically within its capacity."""

class StaticResolver(Protocol):
    """The injected window on the embedded static engine (spec §19.4 verdict lock).

    Implementations live in ``petrichor.services.engine`` and return plain
    data: the domain never interprets a verdict, it stores and serves the
    payload verbatim.
    """

    def capacity(self, *, model: CanonicalModel) -> CapacityReport:
        """Probe the current capacity of the engine over the model."""
        ...

    def resolve_static(
        self, *, model: CanonicalModel, question: CheckQuestion
    ) -> dict[str, JsonValue]:
        """Resolve a statically-triaged question; raise past capacity."""
        ...

    def non_vacuity_guard(
        self, *, model: CanonicalModel, family: CheckFamilyName, kind: KindPattern, formula: str
    ) -> NonVacuityGuard:
        """Compute the non-vacuity guard of a question on the model's initial marking."""
        ...

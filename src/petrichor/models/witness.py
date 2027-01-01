"""Witnesses in the spec §16 format, stored once and referenced n times (spec §16).

Structure = tool: markings, fired transitions, cyclicity, back edge,
normalized here from any engine's run output into the §16 document.
Narration = LLM proposition: one sentence per step, always labeled
``provenance: llm``, never a verdict (spec §16, §19.4). A witness shared by
several violations is stored once, keyed by the content hash of its
structure, and referenced n times by the runs that produced it.

Pure domain, no I/O (ADR-0002): the witness store and the LLM narration
calls are service-layer concerns; this module carries the §16 types, the
content-hash identity and the normalization from the engine wire shape.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal, NewType

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from petrichor.models.checks import RunId
from petrichor.models.petri_canonical import JsonValue

WITNESS_ID_PREFIX = "wit_"
WITNESS_ID_HEX_DIGITS = 12

WitnessId = NewType("WitnessId", str)
"""The content-hash identifier of a stored witness, e.g. ``wit_3f9a1c2b7d4e``."""

type WitnessKind = Literal["counterexample", "trace"]
"""The closed set of witness kinds (spec §16)."""

type NarrationProvenance = Literal["llm"]
"""A narration is always an LLM proposition, never a tool verdict (spec §16)."""

VERDICT_TERMS: frozenset[str] = frozenset({"satisfied", "violated", "unknown", "verdict"})
"""The normalized verdict vocabulary a narration must never carry (spec §19.4).

Mirrors the contract-facing ``VerdictCode`` vocabulary of spec §16 plus the
word ``verdict`` itself, hardcoded as a closed set (same rule as the
original witness module)."""

class WitnessStep(BaseModel):
    """One step of a witness trace (spec §16)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    index: int = Field(ge=0)
    marking: tuple[str, ...]
    fired: str | None

class Narration(BaseModel):
    """One per-step LLM narration, labeled with its provenance (spec §16)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    step_index: int = Field(ge=0)
    text: str = Field(min_length=1)
    provenance: NarrationProvenance = "llm"

class _WitnessPayload(BaseModel):
    """The engine-side witness shape, before the content-hash id is computed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: WitnessKind
    cyclic: bool
    back_edge: int | None = None
    steps: tuple[WitnessStep, ...]

class WitnessRecord(BaseModel):
    """The stored-once witness structure, keyed by its content hash (spec §16)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    witness_id: WitnessId
    kind: WitnessKind
    cyclic: bool
    back_edge: int | None = None
    steps: tuple[WitnessStep, ...]

class WitnessDocument(BaseModel):
    """The §16 witness document served per run: structure, run id, narrations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: RunId
    witness_id: WitnessId
    kind: WitnessKind
    cyclic: bool
    back_edge: int | None = None
    steps: tuple[WitnessStep, ...]
    narrations: tuple[Narration, ...] = ()

class WitnessError(Exception):
    """The run output carries a malformed witness (engine contract violation)."""

def witness_id_of(
    *, kind: WitnessKind, cyclic: bool, back_edge: int | None, steps: tuple[WitnessStep, ...]
) -> WitnessId:
    """The content hash of the witness structure: the dedup key (spec §16)."""
    material = json.dumps(
        {
            "kind": kind,
            "cyclic": cyclic,
            "back_edge": back_edge,
            "steps": [step.model_dump(mode="json") for step in steps],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return WitnessId(f"{WITNESS_ID_PREFIX}{digest[:WITNESS_ID_HEX_DIGITS]}")

def normalize_witness_output(
    *, run_id: RunId, output: dict[str, JsonValue]
) -> WitnessDocument | None:
    """Normalize one run output into the §16 document; None when it has no witness.

    Every engine emits the same witness shape (``{kind, cyclic, back_edge,
    steps}``); a malformed witness is a contract violation, never silently
    dropped.
    """
    raw = output.get("witness")
    if raw is None:
        return None
    try:
        payload = _WitnessPayload.model_validate(raw)
    except ValidationError as error:
        raise WitnessError(f"Run {run_id} carries a malformed witness: {error}") from error
    steps = payload.steps
    witness_id = witness_id_of(
        kind=payload.kind, cyclic=payload.cyclic, back_edge=payload.back_edge, steps=steps
    )
    return WitnessDocument(
        run_id=run_id,
        witness_id=witness_id,
        kind=payload.kind,
        cyclic=payload.cyclic,
        back_edge=payload.back_edge,
        steps=steps,
    )

def witness_record_of(*, document: WitnessDocument) -> WitnessRecord:
    """The stored-once structure of a witness document (without the run id)."""
    return WitnessRecord(
        witness_id=document.witness_id,
        kind=document.kind,
        cyclic=document.cyclic,
        back_edge=document.back_edge,
        steps=document.steps,
    )

def narration_carries_no_verdict(*, text: str) -> bool:
    """The spec §19.4 guard: a narration never contains a verdict term."""
    lowered = text.lower()
    return not any(term in lowered for term in VERDICT_TERMS)

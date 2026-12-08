"""Enumerated mutation baseline over the pure layers (RB-18).

A hand-rolled, deterministic mutant table: each entry names one mutation
of a pure module and a canary pinning the property the mutation breaks.
The harness applies every mutant live, proves its canary catches it,
then restores the real implementation and proves the canary passes: the
kill count is measured on every run, never assumed. The baseline ratchets
only upward - an entry is removed only together with the mutation it
covers, never to make a mutant survive.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from petrichor.models import checks, contract, petri_canonical, questions, triage, witness
from petrichor.models.petri_canonical import (
    InvalidCanonicalModelError,
    PLACEHOLDER_CONTENT_HASH,
    validate_canonical_model,
)
from petrichor.services.engine import mini_engine, verdict
from petrichor.services.engine.mini_engine import NetBeyondCapacityError, explore_state_graph
from philosophes3 import build_philosophes3
from test_engines_mini import toggle_net_payload

PHILOSOPHES3_HASH = "sha256:48fb522c37d91504f4dc22ead01e8be6269eed234d62ab6b562a0fc38f9fb316"
PINNED_ORBITS = 6
PINNED_POSITIVE_INVARIANTS = 6
PINNED_MUTANT_COUNT = 13

Canary = Callable[[], None]

_real_projection = petri_canonical.semantic_projection
_real_question_id = questions.question_id
_real_witness_id_of = witness.witness_id_of


def _toggle_net(pair_count: int) -> petri_canonical.CanonicalModel:
    """A toggle net of 2**pair_count states, from the engine corpus builder."""
    payload = toggle_net_payload(pair_count=pair_count)
    return petri_canonical.build_canonical_model(payload=payload)


# ----------------------------------------------------------------- canaries


def _canary_hash_is_pinned() -> None:
    """The Philosophes-3 content hash is the pinned idempotence pillar."""
    assert build_philosophes3().content_hash == PHILOSOPHES3_HASH


def _canary_corrupted_stored_hash_is_rejected() -> None:
    """A stored hash that differs from the recomputed one is rejected."""

    def call() -> None:
        model = build_philosophes3()
        corrupted = model.model_copy(update={"content_hash": PLACEHOLDER_CONTENT_HASH})
        validate_canonical_model(payload=corrupted.model_dump(mode="json"))

    try:
        call()
    except InvalidCanonicalModelError:
        return
    raise AssertionError("a corrupted stored hash must be rejected")


def _canary_run_key_is_question_sensitive() -> None:
    """Two questions differing only in formula never share a run key."""
    first = checks.CheckQuestion.model_validate(
        {"family": "safety", "kind": "safety.invariant", "formula": "AG (eat_1 <= 1)"}
    )
    second = checks.CheckQuestion.model_validate(
        {"family": "safety", "kind": "safety.invariant", "formula": "AG (eat_2 <= 1)"}
    )
    key_one = checks.run_key(model_id="mdl_x", question=first)
    key_two = checks.run_key(model_id="mdl_x", question=second)
    assert key_one != key_two


def _canary_out_of_family_is_rejected() -> None:
    """An out-of-family pattern is a validation error, never reinterpreted."""

    def call() -> None:
        checks.CheckQuestion.model_validate(
            {"family": "safety", "kind": "reachability.ef", "formula": "AG (eat_1 <= 1)"}
        )

    try:
        call()
    except Exception:  # noqa: BLE001 - any raise means the property is enforced
        return
    raise AssertionError("an out-of-family pattern must be rejected")


def _canary_beyond_capacity_degrades() -> None:
    """A question beyond the static capacity degrades, never silently proves."""
    capacity = triage.CapacityReport.model_validate(
        {
            "place_count": 17,
            "max_places_for_invariants": 16,
            "state_count": 14,
            "max_states": 10000,
        }
    )
    outcome = triage.triage_question(kind="safety.invariant", capacity=capacity)
    assert outcome.kind == "degraded"


def _canary_zero_cost_verdict_validates() -> None:
    """The built-in engine's verdict costs zero tool time."""
    try:
        verdict.Verdict.model_validate({"value": "true", "technique": "tarjan_scc", "cost": 0})
    except Exception as error:  # noqa: BLE001 - named failure, not a pass
        raise AssertionError(f"a zero-cost verdict must validate: {error}") from error


def _canary_toggle_beyond_cap_is_rejected() -> None:
    """The 16384-state toggle net is rejected by the explicit state cap."""

    def call() -> None:
        explore_state_graph(model=_toggle_net(pair_count=14))

    try:
        call()
    except NetBeyondCapacityError:
        return
    raise AssertionError("a net beyond the state cap must be an explicit error")


def _canary_orbits_are_pinned() -> None:
    """Philosophes-3 has exactly six symmetry orbits under the rotation."""
    model = build_philosophes3()
    graph = explore_state_graph(model=model)
    report = mini_engine.symmetry_orbits(model=model, graph=graph)
    assert len(report) == PINNED_ORBITS


def _canary_positive_invariants_are_pinned() -> None:
    """Philosophes-3 has exactly six positive invariants."""
    invariants = mini_engine.positive_invariants(model=build_philosophes3())
    assert len(invariants) == PINNED_POSITIVE_INVARIANTS


def _canary_question_id_is_formula_sensitive() -> None:
    """Two questions differing only in formula never share an id."""
    id_one = questions.question_id(template_id="tpl_s", group_id="grp_1", formula="AG (a <= 1)")
    id_two = questions.question_id(template_id="tpl_s", group_id="grp_1", formula="AG (b <= 1)")
    assert id_one != id_two


def _canary_witness_id_is_structure_sensitive() -> None:
    """Two witnesses differing only in steps never share a dedup id."""
    steps_one = (witness.WitnessStep(index=0, marking=("m1",), fired="t1"),)
    steps_two = (witness.WitnessStep(index=0, marking=("m2",), fired="t1"),)
    id_one = witness.witness_id_of(kind="path", cyclic=False, back_edge=None, steps=steps_one)
    id_two = witness.witness_id_of(kind="path", cyclic=False, back_edge=None, steps=steps_two)
    assert id_one != id_two


def _canary_discordance_is_controversial() -> None:
    """Discordant proofs are controversial, never silently verified."""
    proof_one = contract.ContractProof.model_validate(
        {
            "run_id": "run_a",
            "link": contract.run_link(run_id="run_a"),
            "status": "done",
            "triage": "static",
            "verdict": "satisfied",
            "tool_version": "mini-engine",
        }
    )
    proof_two = contract.ContractProof.model_validate(
        {
            "run_id": "run_b",
            "link": contract.run_link(run_id="run_b"),
            "status": "done",
            "triage": "static",
            "verdict": "violated",
            "tool_version": "mcc",
        }
    )
    status, _count = contract.cross_status_for_proofs(proofs=(proof_one, proof_two))
    assert status == "controversial"


# --------------------------------------------------------------- mutant table
# Each entry: (name, target module, attribute, mutant value, canary).

MUTANTS: list[tuple[str, Any, str, Any, Canary]] = [
    (
        "canonical-json-loses-determinism",
        petri_canonical,
        "canonical_json",
        lambda *, payload: json.dumps(payload),
        _canary_hash_is_pinned,
    ),
    (
        "hash-drops-the-arcs",
        petri_canonical,
        "semantic_projection",
        lambda *, model: {
            key: value
            for key, value in _real_projection(model=model).items()
            if key != "arcs"
        },
        _canary_hash_is_pinned,
    ),
    (
        "stored-hash-trusted-without-recompute",
        petri_canonical,
        "compute_content_hash",
        lambda *, model: model.content_hash,
        _canary_corrupted_stored_hash_is_rejected,
    ),
    (
        "run-key-ignores-the-question",
        checks,
        "run_key",
        lambda *, model_id, question: model_id,
        _canary_run_key_is_question_sensitive,
    ),
    (
        "family-catalogue-accepts-every-pattern",
        checks,
        "FAMILY_PATTERNS",
        {
            family: frozenset().union(*checks.FAMILY_PATTERNS.values())
            for family in checks.FAMILY_PATTERNS
        },
        _canary_out_of_family_is_rejected,
    ),
    (
        "degradation-suppressed",
        triage.CapacityReport,
        "within_static_capacity",
        property(lambda self: True),
        _canary_beyond_capacity_degrades,
    ),
    (
        "static-engine-cost-unchecked",
        verdict,
        "STATIC_ENGINE_COST",
        1,
        _canary_zero_cost_verdict_validates,
    ),
    (
        "state-cap-lifted",
        mini_engine,
        "MAX_REACHABLE_STATES",
        10**9,
        _canary_toggle_beyond_cap_is_rejected,
    ),
    (
        "symmetry-orbits-collapse",
        mini_engine,
        "_automorphisms",
        lambda *, model: (),
        _canary_orbits_are_pinned,
    ),
    (
        "positive-invariants-skipped",
        mini_engine,
        "positive_invariants",
        lambda *, model: (),
        _canary_positive_invariants_are_pinned,
    ),
    (
        "question-id-ignores-the-formula",
        questions,
        "question_id",
        lambda *, template_id, group_id, formula: _real_question_id(
            template_id=template_id, group_id=group_id, formula=""
        ),
        _canary_question_id_is_formula_sensitive,
    ),
    (
        "witness-id-ignores-the-steps",
        witness,
        "witness_id_of",
        lambda *, kind, cyclic, back_edge, steps: _real_witness_id_of(
            kind=kind, cyclic=cyclic, back_edge=back_edge, steps=()
        ),
        _canary_witness_id_is_structure_sensitive,
    ),
    (
        "cross-verification-never-flags-discordance",
        contract,
        "cross_status_for_proofs",
        lambda *, proofs: ("verified_by_n", len(proofs)),
        _canary_discordance_is_controversial,
    ),
]


def test_the_mutant_table_is_pinned_and_unique() -> None:
    """The ratchet: the count is pinned; names are unique; layers all covered."""
    names = [name for name, _target, _attr, _value, _canary in MUTANTS]
    assert len(names) == PINNED_MUTANT_COUNT
    assert len(set(names)) == PINNED_MUTANT_COUNT
    modules = {target for _name, target, _attr, _value, _canary in MUTANTS}
    assert modules == {
        petri_canonical,
        checks,
        triage.CapacityReport,
        verdict,
        mini_engine,
        questions,
        witness,
        contract,
    }


@pytest.mark.parametrize(
    "name,target,attr,value,canary", MUTANTS, ids=[m[0] for m in MUTANTS]
)
def test_every_mutant_is_killed_and_every_canary_is_alive(
    name: str, target: Any, attr: str, value: Any, canary: Canary
) -> None:
    """Apply the mutant, require the canary to catch it, restore, re-check."""
    del name
    original = getattr(target, attr)
    setattr(target, attr, value)
    try:
        with pytest.raises(AssertionError):
            canary()
    finally:
        setattr(target, attr, original)
    canary()

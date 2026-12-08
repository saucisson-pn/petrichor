"""Tests of the pure domain model (RB-16, spec §5, §6, §12, §14, §16, §4.8).

The pins are the domain invariants: the closed family/pattern sets with the
anti-polymorphism rejection, the English triage and status codes, the
stable content-hash identifiers (question, witness, run key), the explicit
degradation branches of the triage, the verdict-free narration guard, and
the cross-verification computation over proofs. No I/O is mocked because
the domain has none: it is pure data and pure functions.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from petrichor.models.checks import (
    FAMILY_PATTERNS,
    RUN_ID_HEX_DIGITS,
    RUN_ID_PREFIX,
    SESSION_ID_HEX_DIGITS,
    SESSION_ID_PREFIX,
    CheckQuestion,
    KindPattern,
    RunId,
    new_run_id,
    new_session_id,
    run_key,
)
from petrichor.models.contract import (
    CONTRACT_VERSION,
    RUN_LINK_PREFIX,
    Clause,
    ContractDocument,
    ContractProof,
    ContractQuestion,
    cross_status_for_proofs,
    run_link,
)
from petrichor.models.petri_canonical import JsonValue, ModelId
from petrichor.models.questions import (
    QUESTION_ID_HEX_DIGITS,
    QUESTION_ID_PREFIX,
    GeneratedQuestion,
    GroupId,
    TemplateId,
    question_id,
)
from petrichor.models.runs import RunError, RunRecord, is_terminal
from petrichor.models.triage import (
    STATIC_KINDS,
    CapacityReport,
    NonVacuityGuard,
    QuestionTriage,
    triage_question,
)
from petrichor.models.witness import (
    WITNESS_ID_HEX_DIGITS,
    WITNESS_ID_PREFIX,
    VERDICT_TERMS,
    Narration,
    WitnessError,
    WitnessStep,
    narration_carries_no_verdict,
    normalize_witness_output,
    witness_id_of,
    witness_record_of,
)


def _question(**overrides: object) -> CheckQuestion:
    """A minimal valid check question, overridable per test."""
    payload: dict[str, object] = {
        "family": "safety",
        "kind": "safety.invariant",
        "formula": "AG (eat_1 <= 1)",
        "parameters": {},
    }
    payload.update(overrides)
    return CheckQuestion.model_validate(payload)

def _capacity(**overrides: object) -> CapacityReport:
    """A within-capacity report, overridable per test."""
    payload: dict[str, object] = {
        "place_count": 12,
        "max_places_for_invariants": 16,
        "state_count": 14,
        "max_states": 10000,
    }
    payload.update(overrides)
    return CapacityReport.model_validate(payload)

def _proof(status: str, verdict: str | None) -> ContractProof:
    """A contract proof with the given run status and verdict."""
    return ContractProof.model_validate(
        {
            "run_id": "run_7c2a9f",
            "link": "/v1/runs/run_7c2a9f",
            "status": status,
            "triage": "static",
            "verdict": verdict,
            "tool_version": "mini-engine",
        }
    )


def test_family_patterns_are_the_closed_normative_sets() -> None:
    """The six families carry exactly the closed pattern sets of the catalogue."""
    assert set(FAMILY_PATTERNS) == {
        "reachability",
        "safety",
        "liveness",
        "recovery",
        "deadlock",
        "structural",
    }
    assert FAMILY_PATTERNS["reachability"] == frozenset(
        {"reachability.ef", "reachability.fireability"}
    )
    assert FAMILY_PATTERNS["safety"] == frozenset(
        {"safety.invariant", "safety.conservation", "safety.state_invariant"}
    )
    assert FAMILY_PATTERNS["liveness"] == frozenset(
        {"liveness.unconditional", "liveness.conditional", "liveness.conditional_disj"}
    )
    assert FAMILY_PATTERNS["recovery"] == frozenset({"recovery.unconditional"})
    assert FAMILY_PATTERNS["deadlock"] == frozenset({"deadlock"})
    assert FAMILY_PATTERNS["structural"] == frozenset(
        {"structural.precondition", "structural.producer", "structural.unique_producer"}
    )

def test_identifier_builders_truncate_to_the_fixed_width() -> None:
    """Session and run identifiers are prefixed and truncated to the fixed width."""
    long_hex = "7c2a9f1234567890abcd"
    session = new_session_id(random_hex=long_hex)
    run = new_run_id(random_hex=long_hex)
    assert session == f"{SESSION_ID_PREFIX}7c2a9f"
    assert run == f"{RUN_ID_PREFIX}7c2a9f"
    assert len(session) == len(SESSION_ID_PREFIX) + SESSION_ID_HEX_DIGITS
    assert len(run) == len(RUN_ID_PREFIX) + RUN_ID_HEX_DIGITS

def test_run_key_is_idempotent_and_sensitive() -> None:
    """The run key is the hash of (model, question): same input, same key."""
    model_id = ModelId("mdl_philosophes3")
    question = _question()
    other_parameters = _question(parameters={"place": "eat_1"})
    other_question = _question(formula="AG (eat_1 <= 2)")
    key = run_key(model_id=model_id, question=question)
    assert key == run_key(model_id=model_id, question=question)
    assert key != run_key(model_id=model_id, question=other_parameters)
    assert key != run_key(model_id=model_id, question=other_question)
    assert key != run_key(model_id=ModelId("mdl_other"), question=question)
    assert key.startswith("sha256:")

def test_check_question_rejects_out_of_family_patterns() -> None:
    """Anti-polymorphism: an out-of-family kind is rejected, never reinterpreted."""
    with pytest.raises(ValidationError, match="outside family"):
        _question(family="safety", kind="reachability.ef")
    with pytest.raises(ValidationError, match="outside family"):
        _question(family="deadlock", kind="safety.invariant")
    assert _question().formula == "AG (eat_1 <= 1)"
    with pytest.raises(ValidationError):
        _question(formula="")
    with pytest.raises(ValidationError):
        _question(unknown_field="rejected")
    frozen = _question()
    with pytest.raises(ValidationError):
        frozen.formula = "AG (eat_1 <= 2)"

def test_verdict_code_vocabulary_is_closed() -> None:
    """The contract-facing verdict vocabulary is exactly three English words."""
    assert VERDICT_TERMS == frozenset({"satisfied", "violated", "unknown", "verdict"})

def test_triage_codes_are_english() -> None:
    """The triage codes are static/mc/degraded, English from day one."""
    mc = triage_question(kind=KindPattern("liveness.unconditional"), capacity=_capacity())
    degraded = triage_question(kind=KindPattern("safety.invariant"), capacity=None)
    static = triage_question(kind=KindPattern("safety.invariant"), capacity=_capacity())
    assert {mc.kind, degraded.kind, static.kind} == {"static", "mc", "degraded"}

def test_triage_mc_for_non_static_pattern() -> None:
    """A pattern outside the static targets goes to a model-checked run."""
    triage = triage_question(kind=KindPattern("liveness.unconditional"), capacity=_capacity())
    assert triage.kind == "mc"
    assert "liveness.unconditional" in triage.justification

def test_triage_degraded_without_probe() -> None:
    """An unknown capacity degrades explicitly, never silently decides."""
    triage = triage_question(kind=KindPattern("safety.invariant"), capacity=None)
    assert triage.kind == "degraded"
    assert "no static proof found" in triage.justification

def test_triage_degraded_beyond_capacity() -> None:
    """A static pattern beyond either cap is demoted to a model-checked run."""
    beyond_states = triage_question(
        kind=KindPattern("safety.invariant"), capacity=_capacity(state_count=None)
    )
    assert beyond_states.kind == "degraded"
    assert "beyond cap" in beyond_states.justification
    beyond_places = triage_question(
        kind=KindPattern("structural.precondition"),
        capacity=_capacity(place_count=17, max_places_for_invariants=16, state_count=14),
    )
    assert beyond_places.kind == "degraded"
    assert "17 places" in beyond_places.justification

def test_triage_static_within_capacity() -> None:
    """A static pattern within both caps is decided by the mini-engine."""
    triage = triage_question(kind=KindPattern("safety.invariant"), capacity=_capacity())
    assert triage.kind == "static"
    assert "mini-engine" in triage.justification
    assert STATIC_KINDS == frozenset(
        {
            "safety.invariant",
            "safety.conservation",
            "safety.state_invariant",
            "structural.precondition",
            "structural.producer",
            "structural.unique_producer",
        }
    )

def test_capacity_report_properties() -> None:
    """The capacity booleans compose the two caps and the unknown state count."""
    within = _capacity()
    assert within.within_invariant_capacity
    assert within.within_state_capacity
    assert within.within_static_capacity
    assert not _capacity(state_count=None).within_state_capacity
    assert not _capacity(state_count=None).within_static_capacity
    assert not _capacity(place_count=17).within_invariant_capacity
    with pytest.raises(ValidationError):
        _capacity(state_count=0)
    with pytest.raises(ValidationError):
        _capacity(max_states=0)

def test_non_vacuity_guard_record() -> None:
    """The guard chip carries its kind, status and detail, frozen."""
    guard = NonVacuityGuard.model_validate(
        {"guard": "ef_phi", "status": "ok", "detail": "eat_1 unmarked at the initial marking"}
    )
    assert guard.guard == "ef_phi"
    assert guard.status == "ok"
    with pytest.raises(ValidationError):
        NonVacuityGuard.model_validate({"status": "ok", "detail": ""})
    with pytest.raises(ValidationError):
        NonVacuityGuard.model_validate({"guard": "ef_phi", "status": "fine", "detail": "x"})

def test_run_record_lifecycle_is_tear_free() -> None:
    """A run is frozen; transitions replace the whole record, never patch it."""
    triage = QuestionTriage.model_validate(
        {"kind": "static", "justification": "within both caps"}
    )
    running = RunRecord.model_validate(
        {
            "run_id": "run_7c2a9f",
            "status": "running",
            "family": "safety",
            "kind": "safety.invariant",
            "formula": "AG (eat_1 <= 1)",
            "model_id": "mdl_philosophes3",
            "input_hash": "sha256:abc",
            "timeout_seconds": 30,
            "tool_version": "mini-engine",
            "triage": {"kind": "static", "justification": "within both caps"},
        }
    )
    assert not is_terminal(run=running)
    assert running.triage == triage
    assert running.output is None and running.command is None
    done = running.model_copy(
        update={
            "status": "done",
            "command": ("verifypn", "--formula", "AG (eat_1 <= 1)"),
            "measured_seconds": 1.5,
            "output": {"verdict": "satisfied"},
        }
    )
    assert is_terminal(run=done)
    assert done.output is not None and done.command is not None
    with pytest.raises(ValidationError):
        done.status = "error"
    failed = running.model_copy(
        update={
            "status": "error",
            "error": RunError.model_validate({"kind": "timeout", "detail": "tool timed out"}),
        }
    )
    assert is_terminal(run=failed)
    assert failed.error == RunError.model_validate({"kind": "timeout", "detail": "tool timed out"})
    with pytest.raises(ValidationError):
        RunRecord.model_validate(
            {
                "run_id": "run_1",
                "status": "running",
                "family": "safety",
                "kind": "safety.invariant",
                "formula": "AG (eat_1 <= 1)",
                "model_id": "mdl_x",
                "input_hash": "sha256:abc",
                "timeout_seconds": 0,
                "tool_version": "mini-engine",
                "triage": {"kind": "static", "justification": "j"},
            }
        )

def test_witness_id_is_the_dedup_key() -> None:
    """The witness id is the content hash of the structure: same, then same."""
    steps = (
        WitnessStep.model_validate({"index": 0, "marking": ("think_1",), "fired": None}),
        WitnessStep.model_validate({"index": 1, "marking": ("eat_1",), "fired": "takeR_1"}),
    )
    first = witness_id_of(kind="counterexample", cyclic=False, back_edge=None, steps=steps)
    same = witness_id_of(kind="counterexample", cyclic=False, back_edge=None, steps=steps)
    other = witness_id_of(kind="trace", cyclic=False, back_edge=None, steps=steps)
    assert first == same
    assert first != other
    assert first.startswith(WITNESS_ID_PREFIX)
    assert len(first) == len(WITNESS_ID_PREFIX) + WITNESS_ID_HEX_DIGITS

def test_normalize_witness_output() -> None:
    """A run output normalizes into the spec 16 document, or rejects as malformed."""
    run_id = RunId("run_7c2a9f")
    output: dict[str, JsonValue] = {
        "witness": {
            "kind": "counterexample",
            "cyclic": True,
            "back_edge": 2,
            "steps": [
                {"index": 0, "marking": ["think_1"], "fired": None},
                {"index": 1, "marking": ["eat_1"], "fired": "takeR_1"},
            ],
        }
    }
    document = normalize_witness_output(run_id=run_id, output=output)
    assert document is not None
    assert document.run_id == run_id
    assert document.kind == "counterexample"
    assert document.cyclic is True
    assert document.back_edge == 2
    assert len(document.steps) == 2
    record = witness_record_of(document=document)
    assert record.witness_id == document.witness_id
    assert record.steps == document.steps
    empty: dict[str, JsonValue] = {"verdict": "satisfied"}
    assert normalize_witness_output(run_id=run_id, output=empty) is None
    malformed: dict[str, JsonValue] = {"witness": {"kind": "counterexample", "steps": "not-a-list"}}
    with pytest.raises(WitnessError, match="malformed witness"):
        normalize_witness_output(run_id=run_id, output=malformed)

def test_narration_never_carries_a_verdict() -> None:
    """The spec 19.4 guard: no narration text contains a verdict term."""
    assert narration_carries_no_verdict(text="Philosopher 1 takes its left fork, then eats.")
    for term in VERDICT_TERMS:
        assert not narration_carries_no_verdict(text=f"the run is {term}")
        assert not narration_carries_no_verdict(text=f"the run is {term.upper()}")
    narration = Narration.model_validate(
        {"step_index": 0, "text": "the cycle closes on the circular wait", "provenance": "llm"}
    )
    assert narration.provenance == "llm"
    with pytest.raises(ValidationError):
        Narration.model_validate({"step_index": 0, "text": "", "provenance": "llm"})

def test_question_id_is_stable() -> None:
    """The question id is the content hash of template + group + formula."""
    base = question_id(
        template_id=TemplateId("tpl_bound"),
        group_id=GroupId("grp_forks"),
        formula="AG (fork_1 <= 1)",
    )
    same = question_id(
        template_id=TemplateId("tpl_bound"),
        group_id=GroupId("grp_forks"),
        formula="AG (fork_1 <= 1)",
    )
    other_group = question_id(
        template_id=TemplateId("tpl_bound"),
        group_id=GroupId("grp_philosophers"),
        formula="AG (fork_1 <= 1)",
    )
    assert base == same
    assert base != other_group
    assert base.startswith(QUESTION_ID_PREFIX)
    assert len(base) == len(QUESTION_ID_PREFIX) + QUESTION_ID_HEX_DIGITS

def test_generated_question_record() -> None:
    """A generated question is frozen data with bounded risk and cost."""
    question = GeneratedQuestion.model_validate(
        {
            "question_id": "q_3f9a1c2b7d4e",
            "template_id": "tpl_bound",
            "family": "safety",
            "kind": "safety.invariant",
            "formula": "AG (fork_1 <= 1)",
            "triage": "static",
            "risk": 3,
            "cost": 0,
            "covers": ["grp_forks"],
            "scenario": "fork usage",
            "guideword": "bound",
            "role": "resource",
        }
    )
    assert question.triage == "static"
    assert question.convergence_hint is None
    with pytest.raises(ValidationError):
        GeneratedQuestion.model_validate(
            {
                "question_id": "q_1",
                "template_id": "tpl_bound",
                "family": "safety",
                "kind": "safety.invariant",
                "formula": "AG (fork_1 <= 1)",
                "triage": "static",
                "risk": 0,
                "cost": 0,
                "covers": [],
                "scenario": "fork usage",
                "guideword": "bound",
                "role": "resource",
            }
        )

def test_clause_record_of_the_three_section_contract() -> None:
    """A clause carries its section, status, provenance and optional run links."""
    clause = Clause.model_validate(
        {
            "clause_id": "cl_deadlock",
            "section": "never",
            "text": "The net never reaches the marking where every philosopher holds a left fork.",
            "status": "refuted",
            "run_id": "run_7c2a9f",
            "source": "template tpl_deadlock x role resource",
        }
    )
    assert clause.section == "never"
    assert clause.status == "refuted"
    assert clause.repairs_run_id is None
    hypothesis = Clause.model_validate(
        {
            "clause_id": "cl_fair",
            "section": "hypo",
            "text": "Under weak fairness the philosopher eventually eats.",
            "status": "hypothesis",
            "source": "human proposition",
            "repairs_run_id": "run_7c2a9f",
        }
    )
    assert hypothesis.run_id is None
    with pytest.raises(ValidationError):
        Clause.model_validate(
            {
                "clause_id": "cl_x",
                "section": "sometimes",
                "text": "x",
                "status": "proved",
                "source": "y",
            }
        )
    assert run_link(run_id=RunId("run_7c2a9f")) == f"{RUN_LINK_PREFIX}run_7c2a9f"

def test_cross_status_over_proofs() -> None:
    """Concordance verifies, discordance is controversial, silence stays unverified."""
    satisfied = _proof("done", "satisfied")
    assert cross_status_for_proofs(proofs=()) == ("unverified", 0)
    assert cross_status_for_proofs(proofs=(satisfied,)) == ("verified_by_n", 1)
    assert cross_status_for_proofs(proofs=(satisfied, _proof("done", "satisfied"))) == (
        "verified_by_n",
        2,
    )
    assert cross_status_for_proofs(
        proofs=(satisfied, _proof("done", "violated"))
    ) == ("controversial", 0)
    assert cross_status_for_proofs(proofs=(_proof("running", None),)) == ("unverified", 0)
    assert cross_status_for_proofs(proofs=(_proof("done", None),)) == ("unverified", 0)

def test_contract_document_roundtrip() -> None:
    """The exportable document builds from pure records and rejects unknowns."""
    document = ContractDocument.model_validate(
        {
            "version": CONTRACT_VERSION,
            "session_id": "ses_7c2a9f",
            "model_id": "mdl_philosophes3",
            "profile": [
                {
                    "entry_id": "entry_1",
                    "elements": "fork_1..3",
                    "proposed_role": "resource",
                    "confidence": 0.9,
                    "evidence": "shared by two philosophers",
                    "accepted": True,
                    "chosen_role": "resource",
                }
            ],
            "questions": [
                {
                    "question_id": "q_3f9a1c2b7d4e",
                    "template_id": "tpl_bound",
                    "family": "safety",
                    "kind": "safety.invariant",
                    "formula": "AG (fork_1 <= 1)",
                    "triage": "static",
                    "risk": 3,
                    "cost": 0,
                    "scenario": "fork usage",
                    "role": "resource",
                    "status": "accept",
                    "cross_status": "verified_by_n",
                    "verified_by": 1,
                }
            ],
            "budget": {
                "budget_seconds": 3600.0,
                "consumed_seconds": 1.5,
                "remaining_seconds": 3598.5,
            },
            "journal": [{"event": "question.arbitrated", "question_id": "q_3f9a1c2b7d4e"}],
        }
    )
    assert document.version == "1.0"
    assert document.profile[0].chosen_role == "resource"
    assert document.questions[0].fairness == "none"
    assert document.questions[0].fairness_status == "none"
    assert document.budget.consumed_seconds == 1.5
    assert document.journal[0]["event"] == "question.arbitrated"
    with pytest.raises(ValidationError):
        document.version = "2.0"
    with pytest.raises(ValidationError):
        ContractDocument.model_validate(
            {
                "version": "1.0",
                "session_id": "ses_1",
                "model_id": "mdl_x",
                "profile": [],
                "questions": [],
                "budget": {"budget_seconds": 0, "consumed_seconds": 0, "remaining_seconds": 0},
                "journal": [],
                "extra": "rejected",
            }
        )

def test_contract_status_codes_are_english_and_closed() -> None:
    """The question, cross and fairness statuses are the closed English sets."""
    payload: dict[str, object] = {
        "question_id": "q_3f9a1c2b7d4e",
        "template_id": "tpl_bound",
        "family": "safety",
        "kind": "safety.invariant",
        "formula": "AG (fork_1 <= 1)",
        "triage": "static",
        "risk": 3,
        "cost": 0,
        "scenario": "fork usage",
        "role": "resource",
        "status": "accept",
        "cross_status": "verified_by_n",
        "verified_by": 1,
    }
    assert ContractQuestion.model_validate(payload).status == "accept"
    for field, value in (
        ("status", "deferred"),
        ("cross_status", "proven"),
        ("fairness", "sometimes"),
        ("fairness_status", "unknown-verdict"),
    ):
        rejected = dict(payload)
        rejected[field] = value
        with pytest.raises(ValidationError):
            ContractQuestion.model_validate(rejected)

"""Executable domain guards (RB-17, spec §12.1, §14.2, §18.1, §19.4, RFC 7807).

The invariants are executable, not documented: only the engine layer
produces verdict values (verified mechanically by scanning every product
module's imports and class definitions), the triage is total and every
degradation carries an explicit justification, a run record never exists
without its triage, the engine's verdict value cannot be built implicitly,
and the anti-polymorphism rejection renders as a typed 422 problem+json
document, verified end to end over HTTP.
"""

from __future__ import annotations

import ast
import http.client
import json
import threading
import time
from collections.abc import Generator
from http import HTTPStatus
from pathlib import Path

import pytest
import uvicorn
from pydantic import ValidationError

from petrichor.infrastructure.store.memory import create_in_memory_store
from petrichor.infrastructure.web.app import create_app
from petrichor.infrastructure.web.problems import (
    CONTENT_TYPE_PROBLEM_JSON,
    PROBLEM_TYPE_BASE_URL,
    REASON_INVALID_BODY,
    REASON_PATTERN_NOT_IN_FAMILY,
    REASON_REFUSAL_REASON_REQUIRED,
    ProblemPayload,
    problem,
    problem_from_check_validation,
)
from petrichor.models.checks import FAMILY_PATTERNS, CheckQuestion, KindPattern
from petrichor.models.runs import RunRecord
from petrichor.models.triage import STATIC_KINDS, CapacityReport, triage_question
from petrichor.services.engine.verdict import Verdict

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src" / "petrichor"
VERDICT_LOCKED_NAMES = {
    "Verdict",
    "VerdictValue",
    "Witness",
    "PathWitness",
    "CycleWitness",
    "MarkedPlaces",
    "StaticTechnique",
}
VERDICT_TYPE_NAMES = {"Verdict", "PathWitness", "CycleWitness"}


def _within_capacity() -> CapacityReport:
    """A within-capacity report of the maquette scale."""
    return CapacityReport.model_validate(
        {"place_count": 12, "max_places_for_invariants": 16, "state_count": 14, "max_states": 10000}
    )


def _beyond_state_capacity() -> CapacityReport:
    """A report whose reachability graph is beyond the state cap."""
    return CapacityReport.model_validate(
        {
            "place_count": 12,
            "max_places_for_invariants": 16,
            "state_count": None,
            "max_states": 10000,
        }
    )


def _beyond_invariant_capacity() -> CapacityReport:
    """A report whose places are beyond the invariant cap."""
    return CapacityReport.model_validate(
        {
            "place_count": 17,
            "max_places_for_invariants": 16,
            "state_count": 14,
            "max_states": 10000,
        }
    )


def test_verdict_lock_no_module_outside_engine_imports_verdict_types() -> None:
    """Only petrichor.services.engine may produce verdict values (spec §19.4)."""
    offenders: list[str] = []
    for path in sorted(SRC_ROOT.rglob("*.py")):
        rel = path.relative_to(SRC_ROOT)
        if len(rel.parts) >= 2 and rel.parts[0] == "services" and rel.parts[1] == "engine":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith("petrichor.services.engine")
            ):
                locked = VERDICT_LOCKED_NAMES.intersection(alias.name for alias in node.names)
                if locked:
                    offenders.append(f"{path}: {sorted(locked)}")
    assert offenders == []


def test_verdict_value_types_are_defined_only_in_the_engine() -> None:
    """The value-carrying verdict types are engine citizens, nowhere else."""
    offenders: list[str] = []
    for path in sorted(SRC_ROOT.rglob("*.py")):
        rel = path.relative_to(SRC_ROOT)
        if len(rel.parts) >= 2 and rel.parts[0] == "services" and rel.parts[1] == "engine":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name in VERDICT_TYPE_NAMES:
                offenders.append(f"{path}: class {node.name}")
    assert offenders == []


def test_triage_is_total_and_degradations_are_explicit() -> None:
    """Every (kind, capacity) pair triages, and every degradation says why (spec §14.2)."""
    kinds = {kind for patterns in FAMILY_PATTERNS.values() for kind in patterns}
    capacities = (None, _within_capacity(), _beyond_state_capacity(), _beyond_invariant_capacity())
    for kind in sorted(kinds):
        for capacity in capacities:
            triage = triage_question(kind=KindPattern(kind), capacity=capacity)
            assert triage.kind in {"static", "mc", "degraded"}
            assert triage.justification
            if triage.kind == "degraded":
                assert "no static proof found" in triage.justification.lower()
            if triage.kind == "static":
                assert kind in STATIC_KINDS
                assert capacity is not None and capacity.within_static_capacity


def test_run_records_never_exist_without_their_triage() -> None:
    """A run record without its triage is a validation error (spec §14.2)."""
    payload: dict[str, object] = {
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
    assert RunRecord.model_validate(payload).triage.justification == "within both caps"
    stripped = dict(payload)
    del stripped["triage"]
    with pytest.raises(ValidationError):
        RunRecord.model_validate(stripped)


def test_engine_verdicts_are_never_implicit() -> None:
    """The value-carrying verdict cannot be built implicitly (spec §14.2, §18.1)."""
    with pytest.raises(ValidationError):
        Verdict.model_validate({"value": "true"})
    with pytest.raises(ValidationError):
        Verdict.model_validate({"value": "maybe", "technique": "bfs_ag_ef", "cost": 0})


def test_out_of_family_rejection_maps_to_a_typed_422_problem() -> None:
    """The anti-polymorphism rejection renders as the typed 422 problem (spec §12.1)."""
    with pytest.raises(ValidationError) as raised:
        CheckQuestion.model_validate(
            {"family": "safety", "kind": "reachability.ef", "formula": "AG (eat_1 <= 1)"}
        )
    payload = problem_from_check_validation(error=raised.value)
    assert payload.status == HTTPStatus.UNPROCESSABLE_ENTITY
    assert payload.reason == REASON_PATTERN_NOT_IN_FAMILY
    document = json.loads(payload.body())
    assert document["type"] == f"{PROBLEM_TYPE_BASE_URL}{REASON_PATTERN_NOT_IN_FAMILY}"
    assert document["title"] == HTTPStatus.UNPROCESSABLE_ENTITY.phrase
    assert document["status"] == HTTPStatus.UNPROCESSABLE_ENTITY.value
    with pytest.raises(ValidationError) as generic:
        CheckQuestion.model_validate(
            {"family": "safety", "kind": "safety.invariant", "formula": ""}
        )
    assert problem_from_check_validation(error=generic.value).reason == REASON_INVALID_BODY


def test_problem_documents_have_a_stable_shape() -> None:
    """The problem document carries its reason in extensions and renders deterministically."""
    payload = problem(
        status=HTTPStatus.UNPROCESSABLE_ENTITY,
        reason=REASON_REFUSAL_REASON_REQUIRED,
        detail="A refusal requires a reason.",
    )
    document = json.loads(payload.body())
    assert set(document) == {"type", "title", "status", "detail", "instance", "extensions"}
    assert document["extensions"] == {"reason": REASON_REFUSAL_REASON_REQUIRED}
    with pytest.raises(ValidationError):
        problem(status=HTTPStatus.UNPROCESSABLE_ENTITY, reason="unknown_reason", detail="x")
    with pytest.raises(ValidationError):
        ProblemPayload.model_validate(
            {
                "status": HTTPStatus.UNPROCESSABLE_ENTITY.value,
                "reason": REASON_INVALID_BODY,
                "detail": "x",
                "unknown": "rejected",
            }
        )


@pytest.fixture
def api_port() -> Generator[int]:
    """Serve the app with an isolated in-memory store on an ephemeral port."""
    app = create_app(store=create_in_memory_store())
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    assert server.started, "the test server did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    yield port
    server.should_exit = True
    thread.join(timeout=10)


def _request(
    port: int, method: str, path: str, payload: dict[str, object] | None = None
) -> tuple[int, str, bytes]:
    """One HTTP request; returns (status, content type, body)."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    body = json.dumps(payload) if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    data = response.read()
    content_type = str(response.getheader("Content-Type"))
    connection.close()
    return response.status, content_type, data


def test_request_validation_renders_problem_json(api_port: int) -> None:
    """A malformed body is a typed 422 problem+json, never the framework default."""
    status, content_type, body = _request(
        api_port, "POST", "/v1/review/verdicts", {"pull_request_number": 42}
    )
    assert status == HTTPStatus.UNPROCESSABLE_ENTITY.value
    assert content_type == CONTENT_TYPE_PROBLEM_JSON
    document = json.loads(body)
    assert document["type"] == f"{PROBLEM_TYPE_BASE_URL}{REASON_INVALID_BODY}"
    assert document["extensions"]["reason"] == REASON_INVALID_BODY


def test_refusal_without_reason_is_a_typed_problem(api_port: int) -> None:
    """A refusal without a reason renders as the typed refusal problem over HTTP."""
    status, content_type, body = _request(
        api_port,
        "POST",
        "/v1/review/verdicts",
        {"pull_request_number": 42, "kind": "refuse", "author": "alban"},
    )
    assert status == HTTPStatus.UNPROCESSABLE_ENTITY.value
    assert content_type == CONTENT_TYPE_PROBLEM_JSON
    document = json.loads(body)
    assert document["type"] == f"{PROBLEM_TYPE_BASE_URL}{REASON_REFUSAL_REASON_REQUIRED}"
    assert document["extensions"]["reason"] == REASON_REFUSAL_REASON_REQUIRED

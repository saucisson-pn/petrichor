"""The executable specification harness (RB-15, spec §18.1, §19.5).

The spec is the judge: the reference findings must be reproduced by the
engine over the reference corpus files themselves, not over a hand-written
net. The maquette PNML, the MCC oracle sample and the dedicated classic
and Symmetric cases of ``data/reference`` are read with the test-side PNML
reader and checked against the pinned findings (14 states, 27 arcs,
1 deadlock, 6 invariants, 6 orbits, cyclic starvation witness) and the
six oracle verdicts (issue #22, spec §17.5).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from philosophes3 import build_philosophes3
from pnml_reader import MalformedPnmlError, UnsupportedPnmlError, read_pnml_file, read_pnml_model
from petrichor.services.engine.mini_engine import (
    UnsupportedFormalismError,
    check_ag_ef,
    check_ef_deadlock,
    explore_state_graph,
    find_starvation_cycle,
    place_invariants,
    positive_invariants,
    structural_bounds,
    symmetry_orbits,
)

if TYPE_CHECKING:
    from petrichor.models.petri_canonical import CanonicalModel
    from petrichor.services.engine.mini_engine import StateGraph

REPO_ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = REPO_ROOT / "data" / "reference" / "corpus"
ORACLES_PATH = REPO_ROOT / "data" / "reference" / "oracles" / "mcc_oracles.json"

MAQUETTE_STATES = 14
MAQUETTE_ARCS = 27
MAQUETTE_KERNEL_INVARIANTS = 6
MAQUETTE_POSITIVE_INVARIANTS = 6
MAQUETTE_ORBITS = 6
MAQUETTE_DEADLOCK_PLACES = frozenset({"hasL_1", "hasL_2", "hasL_3"})
MAQUETTE_BOUND = 1
# The content hash of the Philosophes-3 maquette net, the same net through
# two independent constructions (PNML corpus file and payload builder).
PHILOSOPHES3_NET_HASH = "sha256:48fb522c37d91504f4dc22ead01e8be6269eed234d62ab6b562a0fc38f9fb316"
ORACLE_FAMILIES = frozenset({"deadlock", "liveness", "reachability", "recovery", "safety"})
CLASSIC_STATES = 4
CLASSIC_ARCS = 6
CLASSIC_ORBITS = 2


@dataclass(frozen=True)
class OracleCase:
    """One oracle instance of the MCC sample (issue #22, spec §17.5)."""

    instance_id: str
    family: str
    formula: str
    expected_verdict: str


def _maquette_model() -> CanonicalModel:
    """The maquette net of the corpus, as a validated canonical model."""
    return read_pnml_file(path=CORPUS_DIR / "philosophes3-maquette.pnml")


def _marked_places(*, marking: tuple[int, ...], place_names: tuple[str, ...]) -> frozenset[str]:
    """The names of the places carrying at least one token in ``marking``."""
    return frozenset(
        name for name, tokens in zip(place_names, marking, strict=True) if tokens > 0
    )


def _states_reaching(*, graph: StateGraph, place: str) -> frozenset[tuple[int, ...]]:
    """The states from which ``place`` can become marked (backward BFS)."""
    index_of = {name: position for position, name in enumerate(graph.place_names)}
    target = {state for state in graph.states if state[index_of[place]] > 0}
    predecessors: dict[tuple[int, ...], list[tuple[int, ...]]] = {
        state: [] for state in graph.states
    }
    for state, edges in graph.successors.items():
        for _, successor in edges:
            predecessors[successor].append(state)
    reaching = set(target)
    queue = list(target)
    while queue:
        state = queue.pop()
        for predecessor in predecessors[state]:
            if predecessor not in reaching:
                reaching.add(predecessor)
                queue.append(predecessor)
    return frozenset(reaching)


def _engine_verdict(*, model: CanonicalModel, instance_id: str) -> str:
    """The engine's verdict on one oracle instance, as a satisfied/violated word.

    The M2 harness maps each oracle instance to an explicit predicate over
    the reachability graph; a property-language parser is out of M2 scope
    and the mapping stays keyed and visible, never heuristic.
    """
    graph = explore_state_graph(model=model)
    index_of = {name: position for position, name in enumerate(graph.place_names)}
    if instance_id == "philosophes3-deadlock":
        return "satisfied" if check_ef_deadlock(model=model).value == "true" else "violated"
    if instance_id == "philosophes3-reachability-eat":
        eats = any(state[index_of["eat_1"]] > 0 for state in graph.states)
        return "satisfied" if eats else "violated"
    if instance_id == "philosophes3-safety-1safe":
        safe = all(state[index_of["eat_1"]] <= 1 for state in graph.states)
        return "satisfied" if safe else "violated"
    if instance_id == "philosophes3-safety-noeat":
        eats = any(state[index_of["eat_1"]] > 0 for state in graph.states)
        return "violated" if eats else "satisfied"
    if instance_id == "philosophes3-liveness-eat":
        live = check_ag_ef(model=model, place="eat_1").value == "true"
        return "satisfied" if live else "violated"
    if instance_id == "philosophes3-recovery-eat":
        reaching = _states_reaching(graph=graph, place="eat_1")
        recovers = all(
            state[index_of["think_1"]] == 0 or state in reaching for state in graph.states
        )
        return "satisfied" if recovers else "violated"
    raise AssertionError(f"Unknown oracle instance {instance_id!r}.")


def _load_oracle_cases() -> tuple[OracleCase, ...]:
    """The oracle cases read from the reference corpus file itself."""
    sample = json.loads(ORACLES_PATH.read_text(encoding="utf-8"))
    assert isinstance(sample, dict)
    oracles = sample["oracles"]
    assert isinstance(oracles, list)
    cases: list[OracleCase] = []
    for entry in oracles:
        assert isinstance(entry, dict)
        cases.append(
            OracleCase(
                instance_id=str(entry["instance_id"]),
                family=str(entry["family"]),
                formula=str(entry["formula"]),
                expected_verdict=str(entry["expected_verdict"]),
            )
        )
    return tuple(cases)


ORACLE_CASES = _load_oracle_cases()


def test_maquette_reference_findings() -> None:
    """The maquette PNML reproduces every reference finding of the spec."""
    model = _maquette_model()
    graph = explore_state_graph(model=model)
    assert len(graph.states) == MAQUETTE_STATES
    assert graph.arc_count == MAQUETTE_ARCS
    assert len(graph.deadlocks) == 1
    assert (
        _marked_places(marking=graph.deadlocks[0], place_names=graph.place_names)
        == MAQUETTE_DEADLOCK_PLACES
    )
    assert len(place_invariants(model=model)) == MAQUETTE_KERNEL_INVARIANTS
    assert len(positive_invariants(model=model)) == MAQUETTE_POSITIVE_INVARIANTS
    assert set(structural_bounds(model=model).values()) == {MAQUETTE_BOUND}
    assert len(symmetry_orbits(model=model, graph=graph)) == MAQUETTE_ORBITS


def test_maquette_starvation_witness_is_cyclic() -> None:
    """A reachable cycle never marks ``eat_1``: cyclic starvation (spec §16)."""
    model = _maquette_model()
    cycle = find_starvation_cycle(model=model, place="eat_1")
    assert cycle is not None
    assert len(cycle.states) > 1
    assert all("eat_1" not in {name for name, _ in marking} for marking in cycle.states)


def test_maquette_hash_equals_payload_builder() -> None:
    """The corpus PNML and the payload builder describe the same net.

    Two independent constructions of the Philosophes-3 maquette (the
    bucket-1 corpus file read as PNML, and ``build_philosophes3`` as a raw
    ``petri+json`` document) must carry the same content hash (spec §13).
    """
    assert _maquette_model().content_hash == build_philosophes3().content_hash
    assert _maquette_model().content_hash == PHILOSOPHES3_NET_HASH


def test_maquette_witnesses_are_carrying() -> None:
    """The deadlock and liveness verdicts carry their witnesses (spec §16)."""
    model = _maquette_model()
    deadlock = check_ef_deadlock(model=model)
    assert deadlock.value == "true"
    assert deadlock.witness is not None
    liveness = check_ag_ef(model=model, place="eat_1")
    assert liveness.value == "false"
    assert liveness.witness is not None


def test_oracle_sample_covers_every_check_family() -> None:
    """The MCC sample holds one oracle per check family, six in total."""
    assert len(ORACLE_CASES) == 6
    assert {case.family for case in ORACLE_CASES} == ORACLE_FAMILIES
    assert len({case.instance_id for case in ORACLE_CASES}) == len(ORACLE_CASES)


def test_oracle_sample_model_is_the_maquette_net() -> None:
    """The oracle sample's embedded model is the maquette net, semantically."""
    sample = json.loads(ORACLES_PATH.read_text(encoding="utf-8"))
    assert isinstance(sample, dict)
    model = sample["model"]
    assert isinstance(model, dict)
    places = model["places"]
    assert isinstance(places, list)
    maquette = _maquette_model()
    oracle_places = sorted(
        (str(place["name"]), int(place["initial_marking"])) for place in places
    )
    maquette_places = sorted(
        (place.name, place.initial_marking) for place in maquette.places
    )
    assert oracle_places == maquette_places
    arcs = model["arcs"]
    assert isinstance(arcs, list)
    elements = (*maquette.places, *maquette.transitions)
    names_by_id = {element.id: element.name for element in elements}
    oracle_arcs = sorted(
        (str(arc["source"]), str(arc["target"]), int(arc["weight"])) for arc in arcs
    )
    maquette_arcs = sorted(
        (names_by_id[arc.source], names_by_id[arc.target], arc.weight)
        for arc in maquette.arcs
    )
    assert oracle_arcs == maquette_arcs


@pytest.mark.parametrize(
    "oracle_case", ORACLE_CASES, ids=[case.instance_id for case in ORACLE_CASES]
)
def test_mcc_oracle_reproduced(oracle_case: OracleCase) -> None:
    """The engine reproduces the oracle's expected verdict over the corpus net."""
    verdict = _engine_verdict(model=_maquette_model(), instance_id=oracle_case.instance_id)
    assert verdict == oracle_case.expected_verdict


def test_classic_atomic_take_case() -> None:
    """The dedicated classic take/release case: tiny, deadlock-free, live.

    Atomic fork taking removes the maquette's deadlock: 4 states, 6 arcs,
    no deadlock, and every state can still reach a philosopher eating.
    """
    model = read_pnml_file(path=CORPUS_DIR / "philosophes3.pnml")
    graph = explore_state_graph(model=model)
    assert len(graph.states) == CLASSIC_STATES
    assert graph.arc_count == CLASSIC_ARCS
    assert graph.deadlocks == ()
    assert set(structural_bounds(model=model).values()) == {MAQUETTE_BOUND}
    assert len(symmetry_orbits(model=model, graph=graph)) == CLASSIC_ORBITS
    assert check_ag_ef(model=model, place="eat_1").value == "true"


def test_symmetric_net_imports_non_unfolded_and_is_rejected() -> None:
    """A Symmetric net imports with its color domain; the engine rejects it.

    Explicit rejection rather than a silent unfolding or a half-analysis
    (spec §14.2, §18.5): unfolding is out of M2 scope.
    """
    model = read_pnml_file(path=CORPUS_DIR / "philosophes3-symmetric.pnml")
    assert model.formalism == "symmetric"
    assert model.color_domain == {"classes": ["Fork", "Philosopher"]}
    with pytest.raises(UnsupportedFormalismError):
        explore_state_graph(model=model)
    with pytest.raises(UnsupportedFormalismError):
        check_ag_ef(model=model, place="think_1")


def test_reader_rejects_unsupported_net_type() -> None:
    """A well-formed but unsupported dialect is rejected explicitly."""
    text = '<pnml><net id="n" type="http://example.org/grammar/timed"/></pnml>'
    with pytest.raises(UnsupportedPnmlError):
        read_pnml_model(text=text)


def test_reader_rejects_malformed_documents() -> None:
    """Broken XML and a wrong root element are rejected as malformed."""
    with pytest.raises(MalformedPnmlError):
        read_pnml_model(text="<pnml>")
    with pytest.raises(MalformedPnmlError):
        read_pnml_model(text="<model/>")
    with pytest.raises(MalformedPnmlError):
        read_pnml_model(text="<pnml/>")

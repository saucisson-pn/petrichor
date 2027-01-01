"""Measured static-engine benchmarks over the reference corpus (RB-18).

The engine is measured, never trusted: each benchmark runs a real analysis
over the corpus, pins its correctness against the reference findings, and
bounds its wall-clock time generously - the bounds are sanity rails
against regressions, not performance claims. The measured medians are
recorded in the pull request's worklog card; every CI run re-measures
them implicitly.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

from petrichor.models.petri_canonical import build_canonical_model
from petrichor.services.engine.mini_engine import (
    explore_state_graph,
    positive_invariants,
    symmetry_orbits,
)
from philosophes3 import build_philosophes3
from test_engines_mini import toggle_net_payload

T = TypeVar("T")
REPEATS = 3
PHILOSOPHES3_STATES = 14
PHILOSOPHES3_ARCS = 27
PINNED_ORBITS = 6
PHILOSOPHES3_BUDGET_SECONDS = 5.0
TOGGLE_PAIRS = 10
TOGGLE_STATES = 2**TOGGLE_PAIRS
TOGGLE_BUDGET_SECONDS = 20.0
INVARIANT_PAIRS = 7
INVARIANT_BUDGET_SECONDS = 10.0


def _median_of(operation: Callable[[], T], repeats: int = REPEATS) -> tuple[T, float]:
    """Run `operation` `repeats` times; return the last result and the median."""
    elapsed: list[float] = []
    result: T | None = None
    for _ in range(repeats):
        start = time.perf_counter()
        result = operation()
        elapsed.append(time.perf_counter() - start)
    assert result is not None
    ordered = sorted(elapsed)
    middle = len(ordered) // 2
    if len(ordered) % 2 == 1:
        median = float(ordered[middle])
    else:
        median = (ordered[middle - 1] + ordered[middle]) / 2
    return result, median


def test_philosophes3_full_report_within_budget() -> None:
    """The reference fil rouge analysis is measured and pinned (14/27 states)."""
    graph, median = _median_of(lambda: explore_state_graph(model=build_philosophes3()))
    assert len(graph.states) == PHILOSOPHES3_STATES
    assert graph.arc_count == PHILOSOPHES3_ARCS
    assert len(graph.deadlocks) == 1
    assert median < PHILOSOPHES3_BUDGET_SECONDS


def test_toggle_1024_states_exploration_within_budget() -> None:
    """A 1024-state reachability graph is explored exhaustively, bounded in time."""
    model = build_canonical_model(payload=toggle_net_payload(pair_count=TOGGLE_PAIRS))
    graph, median = _median_of(lambda: explore_state_graph(model=model))
    assert len(graph.states) == TOGGLE_STATES
    assert median < TOGGLE_BUDGET_SECONDS


def test_invariant_enumeration_within_budget() -> None:
    """The 0/1-support enumeration runs over a 14-place net, bounded in time."""
    model = build_canonical_model(payload=toggle_net_payload(pair_count=INVARIANT_PAIRS))
    invariants, median = _median_of(lambda: positive_invariants(model=model))
    assert len(invariants) == INVARIANT_PAIRS
    assert median < INVARIANT_BUDGET_SECONDS


def test_symmetry_orbits_within_budget() -> None:
    """The automorphism search over Philosophes-3 is measured, six orbits pinned."""
    model = build_philosophes3()
    graph = explore_state_graph(model=model)
    orbits, median = _median_of(lambda: symmetry_orbits(model=model, graph=graph))
    assert len(orbits) == PINNED_ORBITS
    assert median < PHILOSOPHES3_BUDGET_SECONDS

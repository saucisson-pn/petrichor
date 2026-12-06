"""Contract harness for the state store (RB-05).

Run against every backend; RB-07 adds PostgreSQL.
"""

import uuid
from typing import TYPE_CHECKING

import pytest

from petrichor.infrastructure.store.memory import InMemoryStore
from petrichor.models.verdict import ReviewVerdict, VerdictKind

if TYPE_CHECKING:
    from collections.abc import Callable

    from petrichor.services.ports import ReviewVerdictStore


@pytest.fixture(params=[InMemoryStore])
def store(request: pytest.FixtureRequest) -> ReviewVerdictStore:
    """Every store backend must satisfy this contract (add PostgreSQL in RB-07)."""
    factory: Callable[[], ReviewVerdictStore] = request.param
    return factory()


def _verdict(pr_number: int = 1) -> ReviewVerdict:
    return ReviewVerdict(pr_number=pr_number, kind=VerdictKind.ACCEPT, author="reviewer")


def test_save_then_get_roundtrip(store: ReviewVerdictStore) -> None:
    """A saved verdict is retrievable by id, unchanged."""
    saved = store.save_verdict(verdict=_verdict())
    fetched = store.get_verdict(verdict_id=str(saved.verdict_id))
    assert fetched == saved


def test_get_unknown_id_returns_none(store: ReviewVerdictStore) -> None:
    """An unknown verdict id yields None, not an error."""
    assert store.get_verdict(verdict_id=str(uuid.uuid4())) is None


def test_list_filters_by_pr_and_orders_oldest_first(store: ReviewVerdictStore) -> None:
    """Listing filters by pr number and returns verdicts oldest first."""
    first = store.save_verdict(verdict=_verdict(pr_number=7))
    second = store.save_verdict(verdict=_verdict(pr_number=8))
    third = store.save_verdict(verdict=_verdict(pr_number=7))
    listed = store.list_verdicts(pr_number=7)
    assert listed == (first, third)
    assert store.list_verdicts() == (first, second, third)

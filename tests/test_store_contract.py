"""Contract harness for the state store (RB-05).

Run against every backend; RB-07 adds PostgreSQL.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from petrichor.infrastructure.store.memory import InMemoryStore
from petrichor.models.verdict import AuthorName, PullRequestNumber, ReviewVerdict, VerdictKind

if TYPE_CHECKING:
    from collections.abc import Callable

    from petrichor.services.ports import ReviewVerdictStore

BASE_TIME = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)


@pytest.fixture(params=[InMemoryStore])
def store(request: pytest.FixtureRequest) -> ReviewVerdictStore:
    """Every store backend must satisfy this contract (add PostgreSQL in RB-07)."""
    factory: Callable[[], ReviewVerdictStore] = request.param
    return factory()


def _verdict(pull_request_number: int = 1, created_at: datetime = BASE_TIME) -> ReviewVerdict:
    return ReviewVerdict(
        verdict_id=uuid.uuid4(),
        created_at=created_at,
        pull_request_number=PullRequestNumber(pull_request_number),
        kind=VerdictKind.ACCEPT,
        author=AuthorName("reviewer"),
    )


def test_save_then_get_roundtrip(store: ReviewVerdictStore) -> None:
    """A saved verdict is retrievable by id, unchanged."""
    saved = store.save_verdict(verdict=_verdict())
    assert store.get_verdict(verdict_id=saved.verdict_id) == saved


def test_get_unknown_id_returns_none(store: ReviewVerdictStore) -> None:
    """An unknown verdict id yields None, not an error."""
    assert store.get_verdict(verdict_id=uuid.uuid4()) is None


def test_list_filters_by_pr_and_orders_oldest_first(store: ReviewVerdictStore) -> None:
    """Listing filters by pr number and returns verdicts oldest first."""
    first = store.save_verdict(verdict=_verdict(pull_request_number=7, created_at=BASE_TIME))
    second = store.save_verdict(
        verdict=_verdict(pull_request_number=8, created_at=BASE_TIME + timedelta(seconds=1))
    )
    third = store.save_verdict(
        verdict=_verdict(pull_request_number=7, created_at=BASE_TIME + timedelta(seconds=2))
    )
    assert store.list_verdicts(pull_request_number=PullRequestNumber(7)) == (first, third)
    assert store.list_verdicts() == (first, second, third)

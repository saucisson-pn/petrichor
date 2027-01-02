"""Contract harness for the state store (RB-05/RB-07).

Every backend must satisfy this contract: in-memory always, PostgreSQL
when DATABASE_URL is set (CI provides a postgres service).
"""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import create_engine, delete

from petrichor.infrastructure.store.memory import InMemoryStore
from petrichor.infrastructure.store.postgres import PostgresStore
from petrichor.infrastructure.store.schema import review_verdicts
from petrichor.models.auth import (
    SESSION_TTL_SECONDS,
    CsrfToken,
    DuplicateSessionError,
    IdToken,
    SessionId,
    Subject,
    WebSession,
)
from petrichor.models.primitives import DatabaseUrl
from petrichor.models.verdict import AuthorName, PullRequestNumber, ReviewVerdict, VerdictKind

if TYPE_CHECKING:
    from collections.abc import Generator

    from sqlalchemy.engine import Engine

    from petrichor.services.ports import ReviewVerdictStore

BASE_TIME = datetime.fromisoformat("2026-12-06T12:00:00+00:00")
DATABASE_URL = os.environ.get("DATABASE_URL")
DEFAULT_SESSION_ID = SessionId("abc123")


@pytest.fixture(scope="session")
def pg_engine() -> Generator[Engine | None]:
    """One shared PostgreSQL engine for the run; None when DATABASE_URL is unset."""
    if not DATABASE_URL:
        yield None
        return
    engine = create_engine(str(DatabaseUrl(DATABASE_URL)))
    yield engine
    engine.dispose()


@pytest.fixture(params=["memory", "postgres"])
def store(
    request: pytest.FixtureRequest, pg_engine: Engine | None
) -> Generator[ReviewVerdictStore]:
    """Build one backend per test, isolated (the PG table is truncated first)."""
    if request.param == "memory":
        yield InMemoryStore()
        return
    if pg_engine is None:
        pytest.skip("DATABASE_URL not set: PostgreSQL backend not probed")
    backend: ReviewVerdictStore = PostgresStore(engine=pg_engine)
    with pg_engine.begin() as connection:
        connection.execute(delete(review_verdicts))
    yield backend


def _verdict(*, pull_request_number: int = 1, created_at: datetime = BASE_TIME) -> ReviewVerdict:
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


def test_list_filters_by_pull_request_and_orders_oldest_first(store: ReviewVerdictStore) -> None:
    """Listing filters by pull request number and returns verdicts oldest first."""
    first = store.save_verdict(verdict=_verdict(pull_request_number=7, created_at=BASE_TIME))
    second = store.save_verdict(
        verdict=_verdict(pull_request_number=8, created_at=BASE_TIME + timedelta(seconds=1))
    )
    third = store.save_verdict(
        verdict=_verdict(pull_request_number=7, created_at=BASE_TIME + timedelta(seconds=2))
    )
    assert store.list_verdicts(pull_request_number=PullRequestNumber(7)) == (first, third)
    assert store.list_verdicts() == (first, second, third)


def _session(*, session_id: SessionId = DEFAULT_SESSION_ID) -> WebSession:
    return WebSession(
        session_id=session_id,
        subject=Subject("alice"),
        created_at=BASE_TIME,
        expires_at=BASE_TIME + timedelta(seconds=SESSION_TTL_SECONDS),
        id_token=IdToken("tok"),
        csrf_token=CsrfToken("csrf-test-token"),
    )


def test_memory_session_duplicate_check_and_insert_are_atomic() -> None:
    """Concurrent saves of one id produce exactly one success, never two writers."""
    store = InMemoryStore()
    worker_count = 16
    barrier = Barrier(worker_count)

    def save() -> str:
        barrier.wait()
        try:
            store.save_session(session=_session())
        except DuplicateSessionError:
            return "duplicate"
        return "saved"

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        futures = [executor.submit(save) for _ in range(worker_count)]
        outcomes = [future.result() for future in futures]
    assert outcomes.count("saved") == 1
    assert outcomes.count("duplicate") == worker_count - 1


def test_session_expiry_is_monotonic() -> None:
    """At every second in [0, 2*TTL], live iff the offset is below the TTL."""
    store = InMemoryStore()
    store.save_session(session=_session())
    for delta in range(0, 2 * SESSION_TTL_SECONDS + 1):
        session = store.get_session(
            session_id=SessionId("abc123"), now=BASE_TIME + timedelta(seconds=delta)
        )
        if delta < SESSION_TTL_SECONDS:
            assert session is not None, delta
        else:
            assert session is None, delta

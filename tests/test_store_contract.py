"""Contract harness for the state store (RB-05/RB-07/RB-19).

Every backend must satisfy this contract: in-memory always, PostgreSQL
when DATABASE_URL is set (CI provides a postgres service).
"""

import os
import sqlite3
import uuid
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Barrier
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import create_engine, delete, event, insert, select, text
from sqlalchemy.exc import IntegrityError
from structlog.testing import capture_logs

from petrichor.infrastructure.store.memory import InMemoryStore
from petrichor.infrastructure.store.migration_schema import POSTGRESQL_DIALECT_NAME
from petrichor.infrastructure.store.postgres import PostgresStore
from petrichor.infrastructure.store.schema import review_verdicts
from petrichor.infrastructure.store.schema import sessions as sessions_table
from petrichor.models.auth import (
    SESSION_TTL_SECONDS,
    AuthError,
    CsrfToken,
    DuplicateSessionError,
    IdToken,
    SessionId,
    SessionPersistenceError,
    Subject,
    WebSession,
)
from petrichor.models.primitives import DatabaseUrl
from petrichor.models.verdict import AuthorName, PullRequestNumber, ReviewVerdict, VerdictKind

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from sqlalchemy.engine import Engine

    from petrichor.services.ports import ReviewVerdictStore, SessionStore

BASE_TIME = datetime.fromisoformat("2026-12-06T12:00:00+00:00")
DATABASE_URL = os.environ.get("DATABASE_URL")
DEFAULT_SESSION_ID = SessionId("abc123")

type DbapiParameters = (
    Sequence[Sequence[object]]
    | Sequence[Mapping[str, object]]
    | Sequence[object]
    | Mapping[str, object]
    | None
)
"""DB-API parameter shapes accepted by SQLAlchemy's cursor event contract."""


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


@pytest.fixture(params=["memory", "postgres"])
def session_store(
    request: pytest.FixtureRequest, pg_engine: Engine | None
) -> Generator[SessionStore]:
    """Build one session backend per test, isolated (the PG table is truncated first)."""
    if request.param == "memory":
        yield InMemoryStore()
        return
    if pg_engine is None:
        pytest.skip("DATABASE_URL not set: PostgreSQL backend not probed")
    backend: SessionStore = PostgresStore(engine=pg_engine)
    with pg_engine.begin() as connection:
        connection.execute(delete(sessions_table))
    yield backend


def _session(*, session_id: SessionId = DEFAULT_SESSION_ID) -> WebSession:
    return WebSession(
        session_id=session_id,
        subject=Subject("alice"),
        created_at=BASE_TIME,
        expires_at=BASE_TIME + timedelta(seconds=SESSION_TTL_SECONDS),
        id_token=IdToken("tok"),
        csrf_token=CsrfToken("csrf-test-token"),
    )


def test_session_roundtrip_and_expiry(session_store: SessionStore) -> None:
    """A session is retrievable until its exact expiry boundary."""
    saved = session_store.save_session(session=_session())
    assert session_store.get_session(session_id=DEFAULT_SESSION_ID, now=BASE_TIME) == saved
    expired_at = BASE_TIME + timedelta(seconds=SESSION_TTL_SECONDS)
    assert session_store.get_session(session_id=DEFAULT_SESSION_ID, now=expired_at) is None


def test_session_duplicate_id_is_a_typed_error(session_store: SessionStore) -> None:
    """A differing duplicate never overwrites the original or logs its bearer id."""
    original = _session()
    session_store.save_session(session=original)
    duplicate = replace(
        original,
        subject=Subject("mallory"),
        id_token=IdToken("replacement-token"),
        csrf_token=CsrfToken("replacement-csrf"),
    )
    with capture_logs() as logs, pytest.raises(DuplicateSessionError):
        session_store.save_session(session=duplicate)
    assert session_store.get_session(session_id=original.session_id, now=BASE_TIME) == original
    assert any(
        entry["event"] == "session.save.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "duplicate_id"
        for entry in logs
    )
    assert all(str(DEFAULT_SESSION_ID) not in str(entry) for entry in logs)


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


def test_session_sections_narrate_the_exact_lookup_decision(
    session_store: SessionStore,
) -> None:
    """The ordered event/level sequence and both delete outcomes are pinned."""
    expired_at = BASE_TIME + timedelta(seconds=SESSION_TTL_SECONDS + 1)
    with capture_logs() as logs:
        session_store.save_session(session=_session())
        assert session_store.get_session(session_id=DEFAULT_SESSION_ID, now=BASE_TIME) is not None
        assert session_store.get_session(session_id=DEFAULT_SESSION_ID, now=expired_at) is None
        assert session_store.get_session(session_id=SessionId("unknown"), now=BASE_TIME) is None
        session_store.delete_session(session_id=DEFAULT_SESSION_ID)
        session_store.delete_session(session_id=DEFAULT_SESSION_ID)
    assert [(entry["event"], entry["log_level"]) for entry in logs] == [
        ("session.saved", "debug"),
        ("session.lookup.hit", "debug"),
        ("session.lookup.expired", "debug"),
        ("session.lookup.miss", "debug"),
        ("session.deleted", "debug"),
        ("session.deleted", "debug"),
    ]
    deleted = [entry for entry in logs if entry["event"] == "session.deleted"]
    assert [entry["existed"] for entry in deleted] == [True, False]


def test_session_expiry_is_monotonic() -> None:
    """At every second in [0, 2*TTL], live iff the offset is below the TTL."""
    store = InMemoryStore()
    store.save_session(session=_session())
    for delta in range(0, 2 * SESSION_TTL_SECONDS + 1):
        session = store.get_session(
            session_id=DEFAULT_SESSION_ID, now=BASE_TIME + timedelta(seconds=delta)
        )
        if delta < SESSION_TTL_SECONDS:
            assert session is not None, delta
        else:
            assert session is None, delta


def test_legacy_session_without_csrf_is_rejected(tmp_path: Path) -> None:
    """The expand-phase reader invalidates NULL-token rows without deleting them."""
    engine = create_engine(f"sqlite:///{tmp_path}/legacy-sessions.db")
    try:
        sessions_table.create(bind=engine, checkfirst=True)
        with engine.begin() as connection:
            connection.execute(
                insert(sessions_table).values(
                    session_id="legacy-session",
                    subject="alice",
                    created_at=BASE_TIME,
                    expires_at=BASE_TIME + timedelta(seconds=SESSION_TTL_SECONDS),
                    id_token="legacy-id-token",  # noqa: S106 - test fixture, not a credential
                    csrf_token=None,
                )
            )
        store = PostgresStore(engine=engine)
        with capture_logs() as logs:
            assert store.get_session(session_id=SessionId("legacy-session"), now=BASE_TIME) is None
        assert any(
            entry["event"] == "session.lookup.rejected"
            and entry["log_level"] == "warning"
            and entry["reason"] == "legacy_session"
            for entry in logs
        )
        with engine.connect() as connection:
            remaining = connection.execute(select(sessions_table)).all()
        assert len(remaining) == 1
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("field_name", "created_at", "expires_at"),
    [
        ("created_at", "2026-12-06 12:00:00", "2026-12-06 20:00:00+00:00"),
        ("expires_at", "2026-12-06 12:00:00+00:00", "2026-12-06 20:00:00"),
    ],
)
def test_session_rejects_naive_postgresql_row_datetimes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    field_name: str,
    created_at: str,
    expires_at: str,
) -> None:
    """The public store rejects each naive timestamp under a PostgreSQL dialect."""
    engine = create_engine(f"sqlite:///{tmp_path}/naive-session-datetimes.db")
    sessions_table.create(bind=engine, checkfirst=True)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO sessions "
                "(session_id, subject, created_at, expires_at, id_token, csrf_token) "
                "VALUES "
                "(:session_id, :subject, :created_at, :expires_at, :id_token, :csrf_token)"
            ),
            {
                "session_id": str(DEFAULT_SESSION_ID),
                "subject": "alice",
                "created_at": created_at,
                "expires_at": expires_at,
                "id_token": "tok",
                "csrf_token": "csrf-test-token",
            },
        )
    monkeypatch.setattr(engine.dialect, "name", POSTGRESQL_DIALECT_NAME)
    try:
        with pytest.raises(SessionPersistenceError, match=f"{field_name} is not timezone-aware"):
            PostgresStore(engine=engine).get_session(session_id=DEFAULT_SESSION_ID, now=BASE_TIME)
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("origin", "expected_error", "reason"),
    [
        (
            sqlite3.IntegrityError("UNIQUE constraint failed: sessions.session_id"),
            DuplicateSessionError,
            "duplicate_id",
        ),
        (
            sqlite3.IntegrityError("NOT NULL constraint failed: sessions.subject"),
            SessionPersistenceError,
            "integrity_error",
        ),
        (
            RuntimeError({"C": "23505", "t": "sessions", "n": "sessions_pkey"}),
            DuplicateSessionError,
            "duplicate_id",
        ),
        (
            RuntimeError({"C": "23502", "t": "sessions"}),
            SessionPersistenceError,
            "integrity_error",
        ),
        (
            RuntimeError({"C": "23505", "t": "sessions", "n": "sessions_subject_key"}),
            SessionPersistenceError,
            "integrity_error",
        ),
    ],
)
def test_postgres_integrity_errors_are_truthful_and_preserve_the_cause(
    tmp_path: Path,
    origin: Exception,
    expected_error: type[AuthError],
    reason: str,
) -> None:
    """Only the expected PK violation is a duplicate; every cause is preserved."""
    engine = create_engine(f"sqlite:///{tmp_path}/integrity-sessions.db")
    sessions_table.create(bind=engine, checkfirst=True)

    def fail_session_insert(
        connection: object,
        cursor: object,
        statement: str,
        parameters: DbapiParameters,
        context: object,
        executemany: bool,
    ) -> None:
        """SQLAlchemy invokes this event listener with its positional callback contract."""
        if statement.startswith("INSERT INTO sessions"):
            raise IntegrityError(statement, parameters, origin)

    event.listen(engine, "before_cursor_execute", fail_session_insert)
    try:
        store = PostgresStore(engine=engine)
        with capture_logs() as logs, pytest.raises(expected_error) as caught:
            store.save_session(session=_session())
        cause = caught.value.__cause__
        assert isinstance(cause, IntegrityError)
        assert cause.orig is origin
        assert any(
            entry["event"] == "session.save.rejected"
            and entry["log_level"] == "warning"
            and entry["reason"] == reason
            for entry in logs
        )
        assert all(str(origin) not in str(entry) for entry in logs)
    finally:
        event.remove(engine, "before_cursor_execute", fail_session_insert)
        engine.dispose()

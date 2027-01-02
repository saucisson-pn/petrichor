"""PostgreSQL implementation of the state-store contract (RB-07/RB-19)."""

import sqlite3
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, NoReturn
from urllib.parse import urlparse

import structlog
from sqlalchemy import RowMapping, create_engine, delete, insert, select
from sqlalchemy.exc import IntegrityError

from petrichor.infrastructure.store.migration_schema import SQLITE_DIALECT_NAME
from petrichor.infrastructure.store.schema import review_verdicts, sessions
from petrichor.models.auth import (
    AuthError,
    CsrfToken,
    DuplicateSessionError,
    IdToken,
    SessionId,
    SessionPersistenceError,
    Subject,
    WebSession,
)
from petrichor.models.migrations import (
    CREATED_AT_COLUMN,
    CSRF_TOKEN_COLUMN,
    EXPIRES_AT_COLUMN,
    ID_TOKEN_COLUMN,
    POSTGRES_PRIMARY_KEY_SUFFIX,
    SESSION_ID_COLUMN,
    SESSIONS_TABLE_NAME,
    SUBJECT_COLUMN,
)
from petrichor.models.verdict import (
    AuthorName,
    PullRequestNumber,
    ReasonText,
    ReviewVerdict,
    VerdictKind,
)

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from petrichor.models.primitives import DatabaseUrl

ALLOWED_SCHEMES = ("postgresql", "postgresql+pg8000")
UNIQUE_SQLSTATE = "23505"

logger = structlog.get_logger(__name__)


def _row_to_verdict(mapping: RowMapping) -> ReviewVerdict:
    """Map one review_verdicts row to the domain record."""
    created_at = mapping["created_at"]
    if not isinstance(created_at, datetime):
        raise TypeError(f"created_at is not a datetime: {type(created_at).__name__}")
    reason = mapping["reason"]
    return ReviewVerdict(
        verdict_id=uuid.UUID(str(mapping["verdict_id"])),
        created_at=created_at,
        pull_request_number=PullRequestNumber(int(mapping["pull_request_number"])),
        kind=VerdictKind(str(mapping["kind"])),
        author=AuthorName(str(mapping["author"])),
        proposed_tests=tuple(item for item in str(mapping["proposed_tests"]).split("\n") if item),
        reason=ReasonText(str(reason)) if reason is not None else None,
    )


def _is_unique_violation(*, error: IntegrityError, table_name: str, column_name: str) -> bool:
    """Identify only the expected primary-key violation, never every constraint."""
    origin = error.orig
    if origin is None:
        return False
    if isinstance(origin, sqlite3.IntegrityError):
        return str(origin) == f"UNIQUE constraint failed: {table_name}.{column_name}"
    if not origin.args:
        return False
    # pg8000 exposes error fields as the first dict argument: C is SQLSTATE,
    # t is the relation, and n is the constraint name. All three must match.
    fields = origin.args[0]
    return (
        isinstance(fields, dict)
        and fields.get("C") == UNIQUE_SQLSTATE
        and fields.get("t") == table_name
        and fields.get("n") == f"{table_name}{POSTGRES_PRIMARY_KEY_SUFFIX}"
    )


def _raise_session_integrity_error(*, error: IntegrityError) -> NoReturn:
    """Map only a session primary-key race to DuplicateSessionError."""
    if _is_unique_violation(
        error=error, table_name=SESSIONS_TABLE_NAME, column_name=SESSION_ID_COLUMN
    ):
        logger.warning("session.save.rejected", reason="duplicate_id")
        raise DuplicateSessionError("session id already exists") from error
    logger.warning(
        "session.save.rejected",
        reason="integrity_error",
        error_type=type(error.orig).__name__,
    )
    raise SessionPersistenceError("session write violated a database constraint") from error


def _row_datetime(
    *,
    value: object,
    field_name: str,
    dialect_name: str,
    error_type: type[AuthError],
) -> datetime:
    """Return an aware datetime, normalizing only SQLite's naive UTC reflection."""
    if not isinstance(value, datetime):
        raise error_type(f"{field_name} is not a datetime")
    if value.tzinfo is None:
        if dialect_name != SQLITE_DIALECT_NAME:
            raise error_type(f"{field_name} is not timezone-aware")
        # Justification: SQLite stores DATETIME(timezone=True) as naive UTC and
        # reflects it without tzinfo; PostgreSQL's schema guard rejects this shape.
        return value.replace(tzinfo=UTC)
    return value


def _persistence_datetime(
    *,
    value: datetime,
    field_name: str,
    dialect_name: str,
    error_type: type[AuthError],
) -> datetime:
    """Normalize aware values to naive UTC only for SQLite's storage format."""
    if value.tzinfo is None:
        raise error_type(f"{field_name} must be timezone-aware")
    if dialect_name == SQLITE_DIALECT_NAME:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


class PostgresStore:
    """Durable store backed by PostgreSQL (schema managed by Alembic, RB-05)."""

    def __init__(self, *, engine: Engine) -> None:
        """Bind the store to a SQLAlchemy engine."""
        self._engine = engine

    def save_verdict(self, *, verdict: ReviewVerdict) -> ReviewVerdict:
        """Insert one verdict."""
        with self._engine.begin() as connection:
            connection.execute(
                insert(review_verdicts).values(
                    verdict_id=verdict.verdict_id,
                    created_at=verdict.created_at,
                    pull_request_number=int(verdict.pull_request_number),
                    kind=verdict.kind.value,
                    author=str(verdict.author),
                    proposed_tests="\n".join(verdict.proposed_tests),
                    reason=str(verdict.reason) if verdict.reason is not None else None,
                )
            )
        return verdict

    def list_verdicts(
        self, *, pull_request_number: PullRequestNumber | None = None
    ) -> tuple[ReviewVerdict, ...]:
        """List verdicts, optionally filtered by pull request number, oldest first."""
        statement = select(review_verdicts).order_by(review_verdicts.c.created_at)
        if pull_request_number is not None:
            statement = statement.where(
                review_verdicts.c.pull_request_number == int(pull_request_number)
            )
        with self._engine.connect() as connection:
            rows = connection.execute(statement).all()
        return tuple(_row_to_verdict(row._mapping) for row in rows)

    def get_verdict(self, *, verdict_id: uuid.UUID) -> ReviewVerdict | None:
        """Fetch one verdict by id, or None."""
        with self._engine.connect() as connection:
            row = connection.execute(
                select(review_verdicts).where(review_verdicts.c.verdict_id == verdict_id)
            ).first()
        return _row_to_verdict(row._mapping) if row is not None else None

    def save_session(self, *, session: WebSession) -> WebSession:
        """Insert atomically; only the primary-key violation means duplicate id."""
        try:
            with self._engine.begin() as connection:
                connection.execute(
                    insert(sessions).values(
                        session_id=str(session.session_id),
                        subject=session.subject,
                        created_at=_persistence_datetime(
                            value=session.created_at,
                            field_name=CREATED_AT_COLUMN,
                            dialect_name=self._engine.dialect.name,
                            error_type=SessionPersistenceError,
                        ),
                        expires_at=_persistence_datetime(
                            value=session.expires_at,
                            field_name=EXPIRES_AT_COLUMN,
                            dialect_name=self._engine.dialect.name,
                            error_type=SessionPersistenceError,
                        ),
                        id_token=session.id_token,
                        csrf_token=session.csrf_token,
                    )
                )
        except IntegrityError as error:
            _raise_session_integrity_error(error=error)
        logger.debug("session.saved")
        return session

    def get_session(self, *, session_id: SessionId, now: datetime) -> WebSession | None:
        """Fetch a live session by id, or None; the expiry decision is narrated."""
        with self._engine.connect() as connection:
            row = connection.execute(
                select(sessions).where(sessions.c.session_id == str(session_id))
            ).first()
        if row is None:
            logger.debug("session.lookup.miss")
            return None
        csrf_token = row._mapping[CSRF_TOKEN_COLUMN]
        if not isinstance(csrf_token, str):
            logger.warning("session.lookup.rejected", reason="legacy_session")
            return None
        session = WebSession(
            session_id=SessionId(str(row._mapping[SESSION_ID_COLUMN])),
            subject=Subject(str(row._mapping[SUBJECT_COLUMN])),
            created_at=_row_datetime(
                value=row._mapping[CREATED_AT_COLUMN],
                field_name=CREATED_AT_COLUMN,
                dialect_name=self._engine.dialect.name,
                error_type=SessionPersistenceError,
            ),
            expires_at=_row_datetime(
                value=row._mapping[EXPIRES_AT_COLUMN],
                field_name=EXPIRES_AT_COLUMN,
                dialect_name=self._engine.dialect.name,
                error_type=SessionPersistenceError,
            ),
            id_token=IdToken(str(row._mapping[ID_TOKEN_COLUMN])),
            csrf_token=CsrfToken(csrf_token),
        )
        if session.expires_at <= now:
            logger.debug("session.lookup.expired")
            return None
        logger.debug("session.lookup.hit")
        return session

    def delete_session(self, *, session_id: SessionId) -> None:
        """Destroy one session; narrate whether a row actually existed."""
        with self._engine.begin() as connection:
            result = connection.execute(
                delete(sessions).where(sessions.c.session_id == str(session_id))
            )
        logger.debug("session.deleted", existed=result.rowcount > 0)


def create_postgres_store(*, database_url: DatabaseUrl) -> PostgresStore:
    """Build the PostgreSQL store from a validated database URL."""
    parsed = urlparse(database_url)
    if parsed.scheme not in ALLOWED_SCHEMES:
        raise ValueError(f"unsupported database URL scheme: {parsed.scheme!r}")
    return PostgresStore(engine=create_engine(str(database_url)))

"""PostgreSQL implementation of the state-store contract (RB-07/RB-19)."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, cast
from urllib.parse import urlparse

from sqlalchemy import RowMapping, create_engine, delete, insert, select

from petrichor.infrastructure.store.schema import review_verdicts, sessions
from petrichor.models.auth import IdToken, SessionId, Subject, WebSession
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
        """Insert one session."""
        with self._engine.begin() as connection:
            connection.execute(
                insert(sessions).values(
                    session_id=str(session.session_id),
                    subject=session.subject,
                    created_at=session.created_at,
                    expires_at=session.expires_at,
                    id_token=session.id_token,
                )
            )
        return session

    def get_session(self, *, session_id: SessionId, now: datetime) -> WebSession | None:
        """Fetch a live session by id, or None."""
        with self._engine.connect() as connection:
            row = connection.execute(
                select(sessions).where(
                    sessions.c.session_id == str(session_id),
                    sessions.c.expires_at > now,
                )
            ).first()
        if row is None:
            return None
        return WebSession(
            session_id=SessionId(str(row._mapping["session_id"])),
            subject=Subject(str(row._mapping["subject"])),
            # Justification: pg8000 returns tz-aware datetimes for DateTime(timezone=True)
            # columns; the cast only reasserts the driver contract.
            created_at=cast("datetime", row._mapping["created_at"]),
            expires_at=cast("datetime", row._mapping["expires_at"]),
            id_token=IdToken(str(row._mapping["id_token"])),
        )

    def delete_session(self, *, session_id: SessionId) -> None:
        """Destroy one session."""
        with self._engine.begin() as connection:
            connection.execute(delete(sessions).where(sessions.c.session_id == str(session_id)))


def create_postgres_store(*, database_url: DatabaseUrl) -> PostgresStore:
    """Build the PostgreSQL store from a validated database URL."""
    parsed = urlparse(database_url)
    if parsed.scheme not in ALLOWED_SCHEMES:
        raise ValueError(f"unsupported database URL scheme: {parsed.scheme!r}")
    return PostgresStore(engine=create_engine(str(database_url)))

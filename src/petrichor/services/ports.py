"""Store ports (RB-05): the state-store contract, implemented per backend."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from petrichor.models.auth import SessionId, WebSession
    from petrichor.models.verdict import PullRequestNumber, ReviewVerdict


class ReviewVerdictStore(Protocol):
    """The durable contract for review verdicts (in-memory now, PostgreSQL in RB-07)."""

    def save_verdict(self, *, verdict: ReviewVerdict) -> ReviewVerdict:
        """Store one verdict."""

    def list_verdicts(
        self, *, pull_request_number: PullRequestNumber | None = None
    ) -> tuple[ReviewVerdict, ...]:
        """List verdicts, optionally filtered by pull request number."""

    def get_verdict(self, *, verdict_id: uuid.UUID) -> ReviewVerdict | None:
        """Fetch one verdict by id, or None."""


class SessionStore(Protocol):
    """The server-side session contract (RB-19): durable sessions, opaque ids."""

    def save_session(self, *, session: WebSession) -> WebSession:
        """Store one session."""

    def get_session(self, *, session_id: SessionId, now: datetime) -> WebSession | None:
        """Fetch a live session by id, or None (expired or unknown)."""

    def delete_session(self, *, session_id: SessionId) -> None:
        """Destroy one session (logout)."""


class AppStore(ReviewVerdictStore, SessionStore, Protocol):
    """The combined store the web app needs (verdicts plus sessions, RB-19)."""

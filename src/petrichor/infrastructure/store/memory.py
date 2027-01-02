"""In-memory implementation of the state-store contract (RB-05/RB-19)."""

from threading import Lock
from typing import TYPE_CHECKING

import structlog

from petrichor.models.auth import DuplicateSessionError

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from petrichor.models.auth import SessionId, WebSession
    from petrichor.models.verdict import PullRequestNumber, ReviewVerdict

logger = structlog.get_logger(__name__)


class InMemoryStore:
    """Default store for local dev and tests; not durable."""

    def __init__(self) -> None:
        """Initialize the empty in-memory store."""
        self._verdicts: dict[uuid.UUID, ReviewVerdict] = {}
        self._sessions: dict[SessionId, WebSession] = {}
        self._session_lock = Lock()

    def save_verdict(self, *, verdict: ReviewVerdict) -> ReviewVerdict:
        """Store a verdict keyed by its id."""
        self._verdicts[verdict.verdict_id] = verdict
        return verdict

    def list_verdicts(
        self, *, pull_request_number: PullRequestNumber | None = None
    ) -> tuple[ReviewVerdict, ...]:
        """List verdicts, optionally filtered by pull request number, oldest first."""
        verdicts = sorted(self._verdicts.values(), key=lambda item: item.created_at)
        if pull_request_number is None:
            return tuple(verdicts)
        return tuple(item for item in verdicts if item.pull_request_number == pull_request_number)

    def get_verdict(self, *, verdict_id: uuid.UUID) -> ReviewVerdict | None:
        """Fetch one verdict by id, or None."""
        return self._verdicts.get(verdict_id)

    def save_session(self, *, session: WebSession) -> WebSession:
        """Store a session keyed by its opaque id; a duplicate id is a typed error."""
        with self._session_lock:
            if session.session_id in self._sessions:
                logger.warning("session.save.rejected", reason="duplicate_id")
                raise DuplicateSessionError("session id already exists")
            self._sessions[session.session_id] = session
        logger.debug("session.saved")
        return session

    def get_session(self, *, session_id: SessionId, now: datetime) -> WebSession | None:
        """Return the session if it exists and is not expired; narrate the decision."""
        session = self._sessions.get(session_id)
        if session is None:
            logger.debug("session.lookup.miss")
            return None
        if session.expires_at <= now:
            logger.debug("session.lookup.expired")
            return None
        logger.debug("session.lookup.hit")
        return session

    def delete_session(self, *, session_id: SessionId) -> None:
        """Destroy a session; narrate whether one actually existed."""
        existed = self._sessions.pop(session_id, None) is not None
        logger.debug("session.deleted", existed=existed)


def create_in_memory_store() -> InMemoryStore:
    """Build the default in-memory store."""
    return InMemoryStore()

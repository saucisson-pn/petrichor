"""In-memory implementation of the state-store contract (RB-05/RB-19)."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from petrichor.models.auth import SessionId, WebSession
    from petrichor.models.verdict import PullRequestNumber, ReviewVerdict


class InMemoryStore:
    """Default store for local dev and tests; not durable."""

    def __init__(self) -> None:
        """Initialize the empty in-memory store."""
        self._verdicts: dict[uuid.UUID, ReviewVerdict] = {}
        self._sessions: dict[SessionId, WebSession] = {}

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
        """Store a session keyed by its opaque id."""
        self._sessions[session.session_id] = session
        return session

    def get_session(self, *, session_id: SessionId, now: datetime) -> WebSession | None:
        """Return the session if it exists and is not expired."""
        session = self._sessions.get(session_id)
        if session is None or session.expires_at <= now:
            return None
        return session

    def delete_session(self, *, session_id: SessionId) -> None:
        """Destroy a session."""
        self._sessions.pop(session_id, None)


def create_in_memory_store() -> InMemoryStore:
    """Build the default in-memory store."""
    return InMemoryStore()

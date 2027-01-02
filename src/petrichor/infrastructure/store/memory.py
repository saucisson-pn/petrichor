"""In-memory implementation of the state-store contract (RB-05/RB-19)."""

from threading import Lock
from typing import TYPE_CHECKING

import structlog

from petrichor.models.auth import (
    DuplicatePendingLoginError,
    DuplicateSessionError,
    PendingLoginPersistenceError,
)
from petrichor.services.sessions import (
    hash_browser_binding,
    hash_pending_login,
    hash_state,
    restore_pending_login,
)

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from petrichor.models.auth import (
        BrowserBinding,
        BrowserBindingHash,
        PendingLogin,
        SessionId,
        State,
        StateHash,
        StoredPendingLogin,
        WebSession,
    )
    from petrichor.models.verdict import PullRequestNumber, ReviewVerdict

logger = structlog.get_logger(__name__)


class InMemoryStore:
    """Default store for local dev and tests; not durable."""

    def __init__(self) -> None:
        """Initialize the empty in-memory store."""
        self._verdicts: dict[uuid.UUID, ReviewVerdict] = {}
        self._sessions: dict[SessionId, WebSession] = {}
        self._session_lock = Lock()
        self._pending_logins: dict[tuple[StateHash, BrowserBindingHash], StoredPendingLogin] = {}
        self._pending_login_lock = Lock()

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

    def create_pending_login(self, *, pending: PendingLogin) -> PendingLogin:
        """Insert hashes only and remove transactions expired at creation."""
        stored = hash_pending_login(pending=pending)
        key = (stored.state_hash, stored.browser_binding_hash)
        with self._pending_login_lock:
            expired = [
                candidate
                for candidate, value in self._pending_logins.items()
                if value.expires_at <= pending.created_at
            ]
            for candidate in expired:
                del self._pending_logins[candidate]
            if any(
                value.state_hash == stored.state_hash for value in self._pending_logins.values()
            ):
                logger.warning("pending_login.save.rejected", reason="duplicate_state")
                raise DuplicatePendingLoginError("pending login state already exists")
            self._pending_logins[key] = stored
        logger.debug("pending_login.created", expired_removed=len(expired))
        return pending

    def pop_pending_login(
        self, *, state: State, browser_binding: BrowserBinding, now: datetime
    ) -> PendingLogin | None:
        """Atomically consume one matching pair of hashes, or none on mismatch."""
        if now.tzinfo is None:
            raise PendingLoginPersistenceError("now must be timezone-aware")
        key = (
            hash_state(state=state),
            hash_browser_binding(browser_binding=browser_binding),
        )
        with self._pending_login_lock:
            stored = self._pending_logins.pop(key, None)
        if stored is None:
            logger.warning("pending_login.unknown_state")
            return None
        pending = restore_pending_login(
            stored=stored,
            state=state,
            browser_binding=browser_binding,
        )
        if pending.expires_at <= now:
            logger.warning("pending_login.expired")
            return None
        logger.debug("pending_login.consumed")
        return pending


def create_in_memory_store() -> InMemoryStore:
    """Build the default in-memory store."""
    return InMemoryStore()

"""Session + pending-login services (RB-19): orchestration over the store ports."""

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import structlog

from petrichor.models.auth import (
    SESSION_TTL_SECONDS,
    CodeVerifier,
    IdToken,
    Nonce,
    SessionId,
    State,
    Subject,
    WebSession,
)

if TYPE_CHECKING:
    from petrichor.services.ports import SessionStore

logger = structlog.get_logger(__name__)

PENDING_LOGIN_TTL_SECONDS = 600
"""A pending login (state/nonce/verifier) lives 10 minutes."""


class PendingLogin:
    """One in-flight authorization request."""

    def __init__(
        self, *, state: State, nonce: Nonce, code_verifier: CodeVerifier, return_to: str
    ) -> None:
        """Carry the PKCE and CSRF material of one login attempt."""
        self.state = state
        self.nonce = nonce
        self.code_verifier = code_verifier
        self.return_to = return_to


class PendingLoginRegistry:
    """In-memory registry of pending logins with a bounded TTL."""

    def __init__(self) -> None:
        """Initialize the empty registry."""
        self._pending: dict[State, tuple[PendingLogin, datetime]] = {}

    def create(
        self,
        *,
        state: State,
        nonce: Nonce,
        code_verifier: CodeVerifier,
        return_to: str,
        now: datetime,
    ) -> PendingLogin:
        """Register a pending login."""
        pending = PendingLogin(
            state=state, nonce=nonce, code_verifier=code_verifier, return_to=return_to
        )
        self._pending[state] = (pending, now + timedelta(seconds=PENDING_LOGIN_TTL_SECONDS))
        logger.debug("pending_login.created", state=state)
        return pending

    def pop(self, *, state: State, now: datetime) -> PendingLogin | None:
        """Consume a pending login by state, or None (unknown or expired)."""
        entry = self._pending.pop(state, None)
        if entry is None:
            return None
        pending, expires = entry
        if expires <= now:
            logger.debug("pending_login.expired", state=state)
            return None
        return pending


def create_session(
    *,
    store: SessionStore,
    subject: Subject,
    id_token: IdToken,
    session_id: SessionId,
    now: datetime,
) -> WebSession:
    """Create and store one server-side session; the id is injected at the boundary."""
    session = WebSession(
        session_id=session_id,
        subject=subject,
        created_at=now,
        expires_at=now + timedelta(seconds=SESSION_TTL_SECONDS),
        id_token=id_token,
    )
    stored = store.save_session(session=session)
    logger.debug("session.created", subject=subject)
    return stored

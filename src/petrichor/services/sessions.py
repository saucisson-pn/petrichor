"""Pure session and pending-login domain services (RB-19)."""

import base64
import hashlib
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import structlog

from petrichor.models.auth import (
    PENDING_LOGIN_TTL_SECONDS,
    SESSION_TTL_SECONDS,
    BrowserBinding,
    BrowserBindingHash,
    CodeVerifier,
    CsrfToken,
    IdToken,
    InvalidPendingLoginError,
    InvalidSessionError,
    Nonce,
    PendingLogin,
    ReturnTo,
    SessionId,
    State,
    StateHash,
    StoredPendingLogin,
    Subject,
    WebSession,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from petrichor.services.ports import SessionStore

logger = structlog.get_logger(__name__)

CSRF_TOKEN_BYTES = 32
"""32 random bytes -> 43-char base64url CSRF token (synchronizer pattern)."""

BROWSER_BINDING_BYTES = 32
"""256 bits of entropy for the initiating-browser login cookie."""


def hash_state(*, state: State) -> StateHash:
    """Hash a high-entropy state for persistence without storing the bearer value."""
    return StateHash(hashlib.sha256(state.encode()).hexdigest())


def hash_browser_binding(*, browser_binding: BrowserBinding) -> BrowserBindingHash:
    """Hash the login cookie so its bearer value is never persisted."""
    return BrowserBindingHash(hashlib.sha256(browser_binding.encode()).hexdigest())


def hash_pending_login(*, pending: PendingLogin) -> StoredPendingLogin:
    """Convert a presented transaction to its hashes-only at-rest shape."""
    return StoredPendingLogin(
        state_hash=hash_state(state=pending.state),
        browser_binding_hash=hash_browser_binding(browser_binding=pending.browser_binding),
        nonce=pending.nonce,
        code_verifier=pending.code_verifier,
        return_to=pending.return_to,
        created_at=pending.created_at,
        expires_at=pending.expires_at,
    )


def restore_pending_login(
    *,
    stored: StoredPendingLogin,
    state: State,
    browser_binding: BrowserBinding,
) -> PendingLogin:
    """Restore presented secrets only after the adapter matched both hashes."""
    return PendingLogin(
        state=state,
        browser_binding=browser_binding,
        nonce=stored.nonce,
        code_verifier=stored.code_verifier,
        return_to=stored.return_to,
        created_at=stored.created_at,
        expires_at=stored.expires_at,
    )


def generate_browser_binding(*, entropy: Callable[[], bytes]) -> BrowserBinding:
    """Generate the random login cookie from exactly 32 injected entropy bytes."""
    random_bytes = entropy()
    if len(random_bytes) != BROWSER_BINDING_BYTES:
        logger.warning("pending_login.binding.rejected", reason="invalid_entropy_length")
        raise InvalidPendingLoginError(
            f"browser binding entropy must contain exactly {BROWSER_BINDING_BYTES} bytes"
        )
    binding = BrowserBinding(base64.urlsafe_b64encode(random_bytes).rstrip(b"=").decode())
    logger.debug("pending_login.binding.generated")
    return binding


def create_pending_login(
    *,
    state: State,
    browser_binding: BrowserBinding,
    nonce: Nonce,
    code_verifier: CodeVerifier,
    return_to: ReturnTo,
    now: datetime,
) -> PendingLogin:
    """Build one bounded transaction and reject non-local return targets."""
    parts = urlsplit(return_to)
    if (
        parts.scheme
        or parts.netloc
        or not return_to.startswith("/")
        or return_to.startswith("//")
        or "\\" in return_to
    ):
        logger.warning("pending_login.rejected", reason="invalid_return_to")
        raise InvalidPendingLoginError("return_to must be a local absolute path")
    pending = PendingLogin(
        state=state,
        browser_binding=browser_binding,
        nonce=nonce,
        code_verifier=code_verifier,
        return_to=return_to,
        created_at=now,
        expires_at=now + timedelta(seconds=PENDING_LOGIN_TTL_SECONDS),
    )
    logger.debug("pending_login.initialized")
    return pending


def generate_csrf_token(*, entropy: Callable[[], bytes]) -> CsrfToken:
    """Generate a 43-character token from exactly 32 injected entropy bytes."""
    random_bytes = entropy()
    if len(random_bytes) != CSRF_TOKEN_BYTES:
        logger.warning("session.csrf.rejected", reason="invalid_entropy_length")
        raise InvalidSessionError(f"CSRF entropy must contain exactly {CSRF_TOKEN_BYTES} bytes")
    token = CsrfToken(base64.urlsafe_b64encode(random_bytes).rstrip(b"=").decode())
    logger.debug("session.csrf.generated")
    return token


def create_session(
    *,
    store: SessionStore,
    subject: Subject,
    id_token: IdToken,
    session_id: SessionId,
    csrf_token: CsrfToken,
    now: datetime,
) -> WebSession:
    """Create and store one server-side session; the id is injected at the boundary."""
    session = WebSession(
        session_id=session_id,
        subject=subject,
        created_at=now,
        expires_at=now + timedelta(seconds=SESSION_TTL_SECONDS),
        id_token=id_token,
        csrf_token=csrf_token,
    )
    stored = store.save_session(session=session)
    logger.debug("session.created", subject=subject)
    return stored

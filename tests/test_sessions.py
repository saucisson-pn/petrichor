"""Session store contract + pending-login tests (RB-19)."""

from datetime import UTC, datetime, timedelta

from structlog.testing import capture_logs

from petrichor.infrastructure.store.memory import InMemoryStore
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
from petrichor.services.sessions import PendingLoginRegistry, create_session

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)


def _session() -> WebSession:
    return WebSession(
        session_id=SessionId("abc123"),
        subject=Subject("alice"),
        created_at=NOW,
        expires_at=NOW + timedelta(seconds=SESSION_TTL_SECONDS),
        id_token=IdToken("tok"),
    )


def test_session_roundtrip_and_expiry() -> None:
    """A session is retrievable until expiry, then gone."""
    store = InMemoryStore()
    store.save_session(session=_session())
    assert store.get_session(session_id=SessionId("abc123"), now=NOW) is not None
    later = NOW + timedelta(seconds=SESSION_TTL_SECONDS + 1)
    assert store.get_session(session_id=SessionId("abc123"), now=later) is None
    store.delete_session(session_id=SessionId("abc123"))
    assert store.get_session(session_id=SessionId("abc123"), now=NOW) is None


def test_create_session_uses_bounded_ttl_and_logs() -> None:
    """create_session stamps the 8 h TTL and narrates session.created."""
    store = InMemoryStore()
    with capture_logs() as logs:
        session = create_session(
            store=store,
            subject=Subject("alice"),
            id_token=IdToken("tok"),
            session_id=SessionId("fixed-id"),
            now=NOW,
        )
    assert (session.expires_at - session.created_at).total_seconds() == SESSION_TTL_SECONDS
    assert any(
        entry["event"] == "session.created" and entry["subject"] == "alice" for entry in logs
    )


def test_pending_login_pop_once_expires_and_logs() -> None:
    """A pending login is consumed once, expires, and both paths narrate DEBUG events."""
    registry = PendingLoginRegistry()
    with capture_logs() as logs:
        registry.create(
            state=State("s"),
            nonce=Nonce("n"),
            code_verifier=CodeVerifier("v"),
            return_to="/ui/",
            now=NOW,
        )
    assert any(entry["event"] == "pending_login.created" for entry in logs)
    assert registry.pop(state=State("s"), now=NOW) is not None
    assert registry.pop(state=State("s"), now=NOW) is None
    with capture_logs() as logs:
        registry.create(
            state=State("t"),
            nonce=Nonce("n"),
            code_verifier=CodeVerifier("v"),
            return_to="/ui/",
            now=NOW,
        )
        assert registry.pop(state=State("t"), now=NOW + timedelta(seconds=601)) is None
    assert any(entry["event"] == "pending_login.expired" for entry in logs)


def test_session_expiry_is_monotonic() -> None:
    """Property: for every t < expires_at the session is live, at/after it is gone."""
    store = InMemoryStore()
    store.save_session(session=_session())
    seconds = SESSION_TTL_SECONDS
    for delta in (0, seconds // 2, seconds - 1):
        assert (
            store.get_session(session_id=SessionId("abc123"), now=NOW + timedelta(seconds=delta))
            is not None
        )
    for delta in (seconds, seconds + 1, seconds * 2):
        assert (
            store.get_session(session_id=SessionId("abc123"), now=NOW + timedelta(seconds=delta))
            is None
        )

"""Session store contract + pending-login tests (RB-19)."""

from datetime import UTC, datetime, timedelta

from petrichor.infrastructure.store.memory import InMemoryStore
from petrichor.models.auth import SESSION_TTL_SECONDS, SessionId, WebSession
from petrichor.services.sessions import PendingLoginRegistry, create_session

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)


def _session() -> WebSession:
    return WebSession(
        session_id=SessionId("abc123"),
        subject="alice",
        created_at=NOW,
        expires_at=NOW + timedelta(seconds=SESSION_TTL_SECONDS),
        id_token="tok",  # noqa: S106 - field name, test fixture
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


def test_create_session_uses_bounded_ttl() -> None:
    """create_session stamps the 8 h TTL."""
    store = InMemoryStore()
    session = create_session(store=store, subject="alice", id_token="tok", now=NOW)  # noqa: S106 - field name
    assert (session.expires_at - session.created_at).total_seconds() == SESSION_TTL_SECONDS


def test_pending_login_pop_once_and_expires() -> None:
    """A pending login is consumed once and expires."""
    registry = PendingLoginRegistry()
    registry.create(state="s", nonce="n", code_verifier="v", return_to="/ui/", now=NOW)
    assert registry.pop(state="s", now=NOW) is not None
    assert registry.pop(state="s", now=NOW) is None
    registry.create(state="t", nonce="n", code_verifier="v", return_to="/ui/", now=NOW)
    assert registry.pop(state="t", now=NOW + timedelta(seconds=601)) is None

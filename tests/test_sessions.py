"""Pure session and pending-login service tests (RB-19)."""

import base64
from datetime import datetime, timedelta
from functools import partial

import pytest
from structlog.testing import capture_logs

from petrichor.infrastructure.store.memory import InMemoryStore
from petrichor.models.auth import (
    BROWSER_BINDING_LENGTH,
    CSRF_TOKEN_ENCODED_LENGTH,
    PENDING_LOGIN_TTL_SECONDS,
    SESSION_ID_LENGTH,
    SESSION_TTL_SECONDS,
    STATE_HASH_LENGTH,
    BrowserBinding,
    BrowserBindingHash,
    CodeVerifier,
    IdToken,
    InvalidPendingLoginError,
    InvalidSessionError,
    Nonce,
    ReturnTo,
    SessionId,
    State,
    StateHash,
    Subject,
)
from petrichor.services.oidc import BASE64URL_ALPHABET
from petrichor.services.sessions import (
    BROWSER_BINDING_BYTES,
    CSRF_TOKEN_BYTES,
    create_pending_login,
    create_session,
    generate_browser_binding,
    generate_csrf_token,
    hash_browser_binding,
    hash_state,
)

NOW = datetime.fromisoformat("2026-12-06T12:00:00+00:00")
CSRF_PROPERTY_INPUTS = (
    *(bytes([value]) * CSRF_TOKEN_BYTES for value in range(256)),
    bytes(range(CSRF_TOKEN_BYTES)),
    bytes(reversed(range(CSRF_TOKEN_BYTES))),
)
"""All repeated-byte inputs plus the ascending and descending 32-byte sequences."""


def _fixed_entropy(*, value: bytes) -> bytes:
    return value


def test_generate_csrf_token_has_the_documented_length() -> None:
    """Exactly 32 entropy bytes produce one narrated 43-character token, never logged."""
    with capture_logs() as logs:
        token = generate_csrf_token(entropy=lambda: b"\x01" * CSRF_TOKEN_BYTES)
    assert len(token) == CSRF_TOKEN_ENCODED_LENGTH
    assert any(
        entry["event"] == "session.csrf.generated" and entry["log_level"] == "debug"
        for entry in logs
    )
    assert all(str(token) not in str(entry) for entry in logs)


def test_generate_csrf_token_roundtrips_258_deterministic_inputs() -> None:
    """Property: every input satisfies length, alphabet, and independent decode."""
    assert len(CSRF_PROPERTY_INPUTS) == 258
    for entropy in CSRF_PROPERTY_INPUTS:
        token = generate_csrf_token(entropy=partial(_fixed_entropy, value=entropy))
        assert len(token) == CSRF_TOKEN_ENCODED_LENGTH
        assert set(token) <= BASE64URL_ALPHABET
        assert "=" not in token
        decoded = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
        assert decoded == entropy


@pytest.mark.parametrize("entropy_size", [1, CSRF_TOKEN_BYTES - 1, CSRF_TOKEN_BYTES + 1, 64])
def test_generate_csrf_token_rejects_wrong_entropy_lengths(entropy_size: int) -> None:
    """Short and long entropy inputs fail typed and narrated without token material."""
    with capture_logs() as logs, pytest.raises(InvalidSessionError):
        generate_csrf_token(entropy=lambda: b"\x01" * entropy_size)
    assert any(
        entry["event"] == "session.csrf.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "invalid_entropy_length"
        for entry in logs
    )


def test_generate_browser_binding_has_the_documented_length() -> None:
    """The login cookie carries 256 bits and never enters the log stream."""
    with capture_logs() as logs:
        binding = generate_browser_binding(entropy=lambda: b"\x01" * BROWSER_BINDING_BYTES)
    assert len(binding) == BROWSER_BINDING_LENGTH
    assert any(
        entry["event"] == "pending_login.binding.generated" and entry["log_level"] == "debug"
        for entry in logs
    )
    assert all(str(binding) not in str(entry) for entry in logs)


def test_generate_browser_binding_rejects_wrong_entropy_lengths() -> None:
    """A short or long browser-binding entropy source fails typed and narrated."""
    for size in (1, BROWSER_BINDING_BYTES - 1, BROWSER_BINDING_BYTES + 1):
        with capture_logs() as logs, pytest.raises(InvalidPendingLoginError):
            generate_browser_binding(entropy=partial(_fixed_entropy, value=b"\x01" * size))
        assert any(
            entry["event"] == "pending_login.binding.rejected"
            and entry["log_level"] == "warning"
            and entry["reason"] == "invalid_entropy_length"
            for entry in logs
        )


def test_hash_browser_binding_matches_the_sha256_known_vector() -> None:
    """The cookie hash uses the same documented SHA-256 contract as state."""
    assert hash_browser_binding(browser_binding=BrowserBinding("state")) == BrowserBindingHash(
        "4ba69735ca53765ed6a709edb56c6ea236b7193a3b29a6b390c346f0f4340e4e"
    )


def test_create_pending_login_builds_a_bounded_secret_free_transaction() -> None:
    """The pure factory stamps the exact TTL and never narrates auth material."""
    with capture_logs() as logs:
        pending = create_pending_login(
            state=State("state-sentinel"),
            browser_binding=BrowserBinding("browser-binding-sentinel"),
            nonce=Nonce("nonce-sentinel"),
            code_verifier=CodeVerifier("verifier-sentinel"),
            return_to=ReturnTo("/ui/"),
            now=NOW,
        )
    assert pending.expires_at - pending.created_at == timedelta(seconds=PENDING_LOGIN_TTL_SECONDS)
    assert any(
        entry["event"] == "pending_login.initialized" and entry["log_level"] == "debug"
        for entry in logs
    )
    secrets = (
        "state-sentinel",
        "browser-binding-sentinel",
        "nonce-sentinel",
        "verifier-sentinel",
    )
    assert all(secret not in str(entry) for entry in logs for secret in secrets)


@pytest.mark.parametrize(
    "return_to",
    ["https://evil.example", "//evil.example", "relative", "/\\evil"],
)
def test_create_pending_login_rejects_non_local_returns(return_to: str) -> None:
    """External, scheme-relative, relative, and backslash targets fail closed."""
    with capture_logs() as logs, pytest.raises(InvalidPendingLoginError):
        create_pending_login(
            state=State("state"),
            browser_binding=BrowserBinding("browser-binding"),
            nonce=Nonce("nonce"),
            code_verifier=CodeVerifier("verifier"),
            return_to=ReturnTo(return_to),
            now=NOW,
        )
    assert any(
        entry["event"] == "pending_login.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "invalid_return_to"
        for entry in logs
    )


def test_hash_state_matches_the_sha256_known_vector() -> None:
    """Only a fixed-length SHA-256 digest is persisted, never the raw state."""
    state = State("state")
    digest = hash_state(state=state)
    assert digest == StateHash("4ba69735ca53765ed6a709edb56c6ea236b7193a3b29a6b390c346f0f4340e4e")
    assert len(digest) == STATE_HASH_LENGTH
    assert str(state) not in digest


def test_create_session_uses_bounded_ttl_and_logs() -> None:
    """create_session stamps the 8 h TTL and narrates session.created."""
    store = InMemoryStore()
    csrf_token = generate_csrf_token(entropy=lambda: b"\x01" * CSRF_TOKEN_BYTES)
    with capture_logs() as logs:
        session = create_session(
            store=store,
            subject=Subject("alice"),
            id_token=IdToken("tok"),
            session_id=SessionId("a" * SESSION_ID_LENGTH),
            csrf_token=csrf_token,
            now=NOW,
        )
    assert (session.expires_at - session.created_at).total_seconds() == SESSION_TTL_SECONDS
    assert session.csrf_token == csrf_token
    assert len(session.session_id) == SESSION_ID_LENGTH
    assert any(
        entry["event"] == "session.created"
        and entry["log_level"] == "debug"
        and entry["subject"] == "alice"
        for entry in logs
    )

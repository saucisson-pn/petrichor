"""Domain-model tests for authentication credentials and persisted sessions."""

from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from petrichor.models.auth import (
    SESSION_TTL_SECONDS,
    AuthSettings,
    BrowserBinding,
    BrowserBindingHash,
    ClientId,
    ClientSecret,
    CodeVerifier,
    CsrfToken,
    IdToken,
    InvalidPendingLoginError,
    IssuerUrl,
    Nonce,
    PendingLogin,
    RedirectUri,
    ReturnTo,
    SessionId,
    State,
    StateHash,
    StoredPendingLogin,
    Subject,
    WebSession,
)

NOW = datetime.fromisoformat("2026-12-06T12:00:00+00:00")


def _pending_login() -> PendingLogin:
    return PendingLogin(
        state=State("state-sentinel"),
        browser_binding=BrowserBinding("browser-binding-sentinel"),
        nonce=Nonce("nonce-sentinel"),
        code_verifier=CodeVerifier("verifier-sentinel"),
        return_to=ReturnTo("/ui/"),
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=10),
    )


def _stored_pending_login() -> StoredPendingLogin:
    return StoredPendingLogin(
        state_hash=StateHash("state-hash-sentinel"),
        browser_binding_hash=BrowserBindingHash("browser-binding-hash-sentinel"),
        nonce=Nonce("stored-nonce-sentinel"),
        code_verifier=CodeVerifier("stored-verifier-sentinel"),
        return_to=ReturnTo("/ui/"),
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=10),
    )


def test_auth_settings_repr_masks_the_client_secret() -> None:
    """The settings representation contains no credential field or value."""
    settings = AuthSettings(
        issuer=IssuerUrl("https://auth.example"),
        client_id=ClientId("petrichor-web"),
        client_secret=ClientSecret("client-secret-sentinel"),
        redirect_uri=RedirectUri("https://petrichor.example/callback"),
    )
    assert "client_secret" not in repr(settings)
    assert "client-secret-sentinel" not in repr(settings)


def test_web_session_repr_masks_every_credential() -> None:
    """The session representation hides its bearer id, id token and CSRF token."""
    session = WebSession(
        session_id=SessionId("session-id-sentinel"),
        subject=Subject("alice"),
        created_at=NOW,
        expires_at=NOW + timedelta(seconds=SESSION_TTL_SECONDS),
        id_token=IdToken("id-token-sentinel"),
        csrf_token=CsrfToken("csrf-token-sentinel"),
    )
    representation = repr(session)
    assert "session_id" not in representation
    assert "id_token" not in representation
    assert "csrf_token" not in representation
    assert all(
        value not in representation
        for value in ("session-id-sentinel", "id-token-sentinel", "csrf-token-sentinel")
    )


def test_pending_login_repr_masks_authorization_secrets() -> None:
    """State, nonce, and PKCE verifier never appear in the transaction repr."""
    pending = _pending_login()
    representation = repr(pending)
    assert all(
        value not in representation
        for value in (
            "state-sentinel",
            "browser-binding-sentinel",
            "nonce-sentinel",
            "verifier-sentinel",
        )
    )
    assert all(
        field_name not in representation
        for field_name in ("state", "browser_binding", "nonce", "code_verifier")
    )


@pytest.mark.parametrize(
    ("created_at", "expires_at"),
    [
        (NOW.replace(tzinfo=None), NOW + timedelta(minutes=10)),
        (NOW, (NOW + timedelta(minutes=10)).replace(tzinfo=None)),
        (NOW, NOW),
        (NOW, NOW - timedelta(seconds=1)),
    ],
)
def test_pending_login_rejects_invalid_timestamps(
    created_at: datetime, expires_at: datetime
) -> None:
    """Naive, zero-length, and negative-lifetime transactions fail at creation."""
    with pytest.raises(InvalidPendingLoginError):
        replace(_pending_login(), created_at=created_at, expires_at=expires_at)


def test_stored_pending_login_repr_masks_authorization_secrets() -> None:
    """At-rest hashes and bearer material never appear in the stored repr."""
    stored = _stored_pending_login()
    representation = repr(stored)
    assert all(
        value not in representation
        for value in (
            "state-hash-sentinel",
            "browser-binding-hash-sentinel",
            "stored-nonce-sentinel",
            "stored-verifier-sentinel",
        )
    )
    assert all(
        field_name not in representation
        for field_name in ("state_hash", "browser_binding_hash", "nonce", "code_verifier")
    )


@pytest.mark.parametrize(
    ("created_at", "expires_at"),
    [
        (NOW.replace(tzinfo=None), NOW + timedelta(minutes=10)),
        (NOW, (NOW + timedelta(minutes=10)).replace(tzinfo=None)),
        (NOW, NOW),
        (NOW, NOW - timedelta(seconds=1)),
    ],
)
def test_stored_pending_login_rejects_invalid_timestamps(
    created_at: datetime, expires_at: datetime
) -> None:
    """Stored transactions enforce the same temporal contract at creation."""
    with pytest.raises(InvalidPendingLoginError):
        replace(_stored_pending_login(), created_at=created_at, expires_at=expires_at)

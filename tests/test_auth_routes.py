"""Auth-configuration tests (RB-19): branded settings and durable fail-fast."""

import pytest
from structlog.testing import capture_logs

from petrichor.infrastructure.store.memory import InMemoryStore
from petrichor.infrastructure.web import app as app_module
from petrichor.infrastructure.web.auth_routes import auth_settings
from petrichor.models.auth import (
    AuthConfigurationError,
    AuthSettings,
    ClientId,
    ClientSecret,
    IssuerUrl,
    RedirectUri,
)

ISSUER = "https://auth.example"


def _set_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_ISSUER", ISSUER)
    monkeypatch.setenv("AUTH_CLIENT_ID", "petrichor-web")
    monkeypatch.setenv("AUTH_CLIENT_SECRET", "test-secret")


def test_auth_settings_parses_branded_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    """auth_settings returns the branded AuthSettings, with the redirect_uri default."""
    _set_auth_env(monkeypatch)
    monkeypatch.delenv("AUTH_REDIRECT_URI", raising=False)
    with capture_logs() as logs:
        settings = auth_settings()
    assert settings == AuthSettings(
        issuer=IssuerUrl(ISSUER),
        client_id=ClientId("petrichor-web"),
        client_secret=ClientSecret("test-secret"),
        redirect_uri=RedirectUri("https://petrichor.linard.fr/v1/auth/callback"),
    )
    assert any(
        entry["event"] == "auth.settings.resolved" and entry["log_level"] == "debug"
        for entry in logs
    )
    monkeypatch.setenv("AUTH_REDIRECT_URI", "https://other.example/callback")
    overridden = auth_settings()
    assert overridden is not None
    assert overridden.redirect_uri == RedirectUri("https://other.example/callback")


def test_auth_settings_fail_closed_when_any_credential_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """auth_settings returns None as soon as one required credential is unset."""
    for missing in ("AUTH_ISSUER", "AUTH_CLIENT_ID", "AUTH_CLIENT_SECRET"):
        _set_auth_env(monkeypatch)
        monkeypatch.delenv(missing, raising=False)
        with capture_logs() as logs:
            assert auth_settings() is None, missing
        assert any(
            entry["event"] == "auth.settings.rejected"
            and entry["log_level"] == "warning"
            and entry["reason"] == "incomplete_configuration"
            and entry["missing"] == [missing]
            for entry in logs
        )


def test_auth_requires_a_durable_store_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AUTH without DATABASE_URL fails fast instead of creating per-worker memory."""
    _set_auth_env(monkeypatch)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with capture_logs() as logs, pytest.raises(AuthConfigurationError, match="DATABASE_URL"):
        app_module.create_app(ui_dir=None)
    assert any(
        entry["event"] == "app.store.rejected"
        and entry["log_level"] == "error"
        and entry["reason"] == "durable_store_required"
        for entry in logs
    )


def test_app_narrates_disabled_settings_and_an_injected_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No AUTH env and an explicit memory store are narrated without values."""
    for name in ("AUTH_ISSUER", "AUTH_CLIENT_ID", "AUTH_CLIENT_SECRET", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    with capture_logs() as logs:
        app_module.create_app(store=InMemoryStore(), ui_dir=None)
    assert any(
        entry["event"] == "auth.settings.disabled" and entry["log_level"] == "debug"
        for entry in logs
    )
    assert any(
        entry["event"] == "app.store.selected"
        and entry["log_level"] == "debug"
        and entry["backend"] == "InMemoryStore"
        and entry["injected"] is True
        for entry in logs
    )
    assert all("test-secret" not in str(entry) for entry in logs)

"""Auth-route tests (RB-19): configuration, login wiring and problem+json."""

import asyncio
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from structlog.testing import capture_logs

from petrichor.infrastructure.store.memory import InMemoryStore
from petrichor.infrastructure.web import app as app_module
from petrichor.infrastructure.web.auth_routes import auth_settings
from petrichor.models.auth import (
    LOGIN_BINDING_COOKIE,
    LOGIN_BINDING_COOKIE_PATH,
    PENDING_LOGIN_TTL_SECONDS,
    AuthConfigurationError,
    AuthSettings,
    ClientId,
    ClientSecret,
    DiscoveryDocument,
    DiscoveryError,
    DuplicatePendingLoginError,
    EndpointUrl,
    IssuerUrl,
    RedirectUri,
)

ISSUER = "https://auth.example"


def _set_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_ISSUER", ISSUER)
    monkeypatch.setenv("AUTH_CLIENT_ID", "petrichor-web")
    monkeypatch.setenv("AUTH_CLIENT_SECRET", "test-secret")


def _cookie_header(*, response: httpx.Response, name: str) -> str:
    """Return one Set-Cookie header by name from a multi-cookie response."""
    headers = [
        header
        for header in response.headers.get_list("set-cookie")
        if header.startswith(f"{name}=")
    ]
    assert len(headers) == 1, name
    return headers[0]


class StubOidcProvider:
    """Discovery-only provider stub for the login route."""

    def __init__(self) -> None:
        self.nonce = ""
        self.fail_discovery = False

    def discovery(self) -> DiscoveryDocument:
        """Serve fixed discovery metadata or the injected failure."""
        if self.fail_discovery:
            raise DiscoveryError("discovery sentinel")
        return DiscoveryDocument(
            issuer=IssuerUrl(ISSUER),
            authorization_endpoint=EndpointUrl(f"{ISSUER}/oauth/v2/authorize"),
            token_endpoint=EndpointUrl(f"{ISSUER}/oauth/v2/token"),
            jwks_uri=EndpointUrl(f"{ISSUER}/oauth/v2/keys"),
            end_session_endpoint=EndpointUrl(f"{ISSUER}/oauth/v2/logout"),
        )


def _configured_client(
    *, monkeypatch: pytest.MonkeyPatch
) -> tuple[httpx.AsyncClient, InMemoryStore, StubOidcProvider]:
    stub = StubOidcProvider()
    _set_auth_env(monkeypatch)
    monkeypatch.setattr(app_module, "OidcClient", lambda *, issuer, http_client: stub)
    store = InMemoryStore()
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_module.create_app(store=store, ui_dir=None)),
        base_url="https://testserver",
        follow_redirects=False,
    )
    return client, store, stub


def _get(*, client: httpx.AsyncClient, path: str) -> httpx.Response:
    return asyncio.run(client.get(path, follow_redirects=False))


def _assert_problem(response: httpx.Response, *, status_code: int) -> None:
    """Assert the complete RFC 7807 shape shared by every auth error."""
    assert response.status_code == status_code
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert set(body) == {"type", "title", "status", "detail"}
    assert body["type"] == "about:blank"
    assert body["title"] == "Invalid request"
    assert body["status"] == status_code
    assert isinstance(body["detail"], str)


def _login_query(*, client: httpx.AsyncClient, stub: StubOidcProvider) -> dict[str, list[str]]:
    login = _get(client=client, path="/v1/auth/login")
    assert login.status_code == 303
    binding_header = _cookie_header(response=login, name=LOGIN_BINDING_COOKIE)
    assert "HttpOnly" in binding_header
    assert "Secure" in binding_header
    assert "samesite=lax" in binding_header.lower()
    assert f"Path={LOGIN_BINDING_COOKIE_PATH}" in binding_header
    assert f"Max-Age={PENDING_LOGIN_TTL_SECONDS}" in binding_header
    assert client.cookies.get(LOGIN_BINDING_COOKIE) is not None
    query = parse_qs(urlparse(login.headers["location"]).query)
    stub.nonce = query["nonce"][0]
    return query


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


def test_fail_closed_401_without_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without AUTH_ISSUER the login route exists and answers 401 problem+json."""
    for name in ("AUTH_ISSUER", "AUTH_CLIENT_ID", "AUTH_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(
            app=app_module.create_app(store=InMemoryStore(), ui_dir=None)
        ),
        base_url="https://testserver",
        follow_redirects=False,
    )
    response = _get(client=client, path="/v1/auth/login")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")


def test_login_redirects_with_pkce(monkeypatch: pytest.MonkeyPatch) -> None:
    """GET /v1/auth/login answers 303 to the IdP with state, nonce and S256 challenge."""
    client, _, stub = _configured_client(monkeypatch=monkeypatch)
    with capture_logs() as logs:
        query = _login_query(client=client, stub=stub)
    assert any(
        entry["event"] == "auth.login.started" and entry["log_level"] == "debug" for entry in logs
    )
    assert any(
        entry["event"] == "auth.login.discovered" and entry["log_level"] == "debug"
        for entry in logs
    )
    assert any(
        entry["event"] == "auth.login.binding_cookie_set" and entry["log_level"] == "debug"
        for entry in logs
    )
    assert query["code_challenge_method"] == ["S256"]
    assert query["response_type"] == ["code"]
    assert query["state"]
    assert all(query["state"][0] not in str(entry) for entry in logs)
    binding = client.cookies.get(LOGIN_BINDING_COOKIE)
    assert binding is not None
    assert all(binding not in str(entry) for entry in logs)


def test_login_discovery_failure_is_502_problem_json(monkeypatch: pytest.MonkeyPatch) -> None:
    """An IdP discovery failure on login uses the documented 502 payload."""
    client, store, stub = _configured_client(monkeypatch=monkeypatch)
    stub.fail_discovery = True

    def fail_create(*, pending: object) -> None:
        pytest.fail("discovery failure must not leave a pending transaction")

    monkeypatch.setattr(store, "create_pending_login", fail_create)
    with capture_logs() as logs:
        response = _get(client=client, path="/v1/auth/login")
    _assert_problem(response, status_code=502)
    assert any(
        entry["event"] == "auth.discovery.rejected" and entry["log_level"] == "warning"
        for entry in logs
    )


def test_login_duplicate_pending_state_is_409_problem_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rare state collision is a typed conflict, never an overwrite or 500."""
    client, store, _stub = _configured_client(monkeypatch=monkeypatch)

    def fail_create(*, pending: object) -> None:
        raise DuplicatePendingLoginError("pending login state already exists")

    monkeypatch.setattr(store, "create_pending_login", fail_create)
    with capture_logs() as logs:
        response = _get(client=client, path="/v1/auth/login")
    _assert_problem(response, status_code=409)
    assert any(
        entry["event"] == "auth.login.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "duplicate_pending_login"
        for entry in logs
    )

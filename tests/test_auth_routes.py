"""Auth-route tests (RB-19): login/callback/logout wiring, cookie, fail-closed 401."""

from __future__ import annotations

import asyncio
import base64
import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import APIRouter
from fastapi.routing import APIRoute
from structlog.testing import capture_logs

from petrichor.infrastructure.store.memory import InMemoryStore
from petrichor.infrastructure.web import app as app_module
from petrichor.infrastructure.web.auth_routes import auth_settings, register_auth_routes
from petrichor.models.auth import (
    CSRF_HEADER,
    LOGIN_BINDING_COOKIE,
    LOGIN_BINDING_COOKIE_PATH,
    PENDING_LOGIN_TTL_SECONDS,
    SESSION_COOKIE,
    SESSION_ID_LENGTH,
    AuthConfigurationError,
    AuthError,
    AuthorizationCode,
    AuthSettings,
    ClientId,
    ClientSecret,
    CodeExchangeError,
    CodeVerifier,
    DiscoveryDocument,
    DiscoveryError,
    DuplicatePendingLoginError,
    DuplicateSessionError,
    EndpointUrl,
    IdToken,
    InvalidSessionError,
    IssuerUrl,
    JsonWebKey,
    JwkExponent,
    JwkModulus,
    JwkSet,
    RedirectUri,
    SessionId,
    WebSession,
)

if TYPE_CHECKING:
    from collections.abc import MutableMapping

ISSUER = "https://auth.example"

type RsaKeypair = tuple[rsa.RSAPrivateKey, JwkModulus, JwkExponent]

DISCOVERY = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/oauth/v2/authorize",
    "token_endpoint": f"{ISSUER}/oauth/v2/token",
    "jwks_uri": f"{ISSUER}/oauth/v2/keys",
    "end_session_endpoint": f"{ISSUER}/oauth/v2/logout",
}


def _discovery_document() -> DiscoveryDocument:
    """The stub's discovery document, parsed into the domain type."""
    return DiscoveryDocument(
        issuer=IssuerUrl(DISCOVERY["issuer"]),
        authorization_endpoint=EndpointUrl(DISCOVERY["authorization_endpoint"]),
        token_endpoint=EndpointUrl(DISCOVERY["token_endpoint"]),
        jwks_uri=EndpointUrl(DISCOVERY["jwks_uri"]),
        end_session_endpoint=EndpointUrl(DISCOVERY["end_session_endpoint"]),
    )


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _cookie_header(*, response: httpx.Response, name: str) -> str:
    """Return one Set-Cookie header by name from a multi-cookie response."""
    headers = [
        header
        for header in response.headers.get_list("set-cookie")
        if header.startswith(f"{name}=")
    ]
    assert len(headers) == 1, name
    return headers[0]


@pytest.fixture(scope="module")
def rsa_keypair() -> RsaKeypair:
    """A dev-only RSA keypair; returns the key and its JWK n/e."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = key.public_key().public_numbers()
    return (
        key,
        JwkModulus(_base64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big"))),
        JwkExponent(_base64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big"))),
    )


def _make_id_token(key: rsa.RSAPrivateKey, *, nonce: str, tampered: bool = False) -> str:
    now = datetime.now(UTC)
    header = _base64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    payload = _base64url(
        json.dumps(
            {
                "iss": ISSUER,
                "aud": "petrichor-web",
                "sub": "alice",
                "exp": int((now + timedelta(hours=1)).timestamp()),
                "iat": int(now.timestamp()),
                "nonce": nonce,
            }
        ).encode()
    )
    signature = key.sign(f"{header}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())
    signature_base64 = _base64url(signature)
    if tampered:
        replacement = "AA" if not signature_base64.startswith("AA") else "BB"
        signature_base64 = replacement + signature_base64[2:]
    return f"{header}.{payload}.{signature_base64}"


class StubOidcProvider:
    """In-memory OidcProvider: serves fixed discovery/JWKS and a signed id_token."""

    def __init__(self, *, key: rsa.RSAPrivateKey, jwk_n: JwkModulus, jwk_e: JwkExponent) -> None:
        """Bind the stub to the test signing key."""
        self._key = key
        self._jwk_n = jwk_n
        self._jwk_e = jwk_e
        self.nonce = ""
        self.tampered = False
        self.fail_discovery = False
        self.fail_exchange = False
        self.fail_jwks = False

    def discovery(self) -> DiscoveryDocument:
        """Serve the fixed discovery document or the injected provider failure."""
        if self.fail_discovery:
            raise DiscoveryError("discovery sentinel")
        return _discovery_document()

    def jwks(self) -> JwkSet:
        """Serve the test public key or the injected external JWKS failure."""
        if self.fail_jwks:
            raise DiscoveryError("jwks sentinel")
        return JwkSet(keys=(JsonWebKey(alg="RS256", n=self._jwk_n, e=self._jwk_e),))

    def exchange_code(
        self,
        *,
        code: AuthorizationCode,
        code_verifier: CodeVerifier,
        redirect_uri: RedirectUri,
        client_id: ClientId,
        client_secret: ClientSecret,
    ) -> IdToken:
        """Return a signed id_token or the injected external exchange failure."""
        if self.fail_exchange:
            raise CodeExchangeError("code exchange sentinel")
        return IdToken(_make_id_token(self._key, nonce=self.nonce, tampered=self.tampered))


class FailingSessionStore(InMemoryStore):
    """Repo-owned port fake raising a typed error from public session persistence."""

    def __init__(self, *, error: AuthError) -> None:
        super().__init__()
        self._error = error

    def save_session(self, *, session: WebSession) -> WebSession:
        """Raise the injected domain error through the SessionStore port."""
        raise self._error


def _set_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_ISSUER", ISSUER)
    monkeypatch.setenv("AUTH_CLIENT_ID", "petrichor-web")
    monkeypatch.setenv("AUTH_CLIENT_SECRET", "test-secret")


def _configured_client(
    *,
    monkeypatch: pytest.MonkeyPatch,
    rsa_keypair: RsaKeypair,
    store: InMemoryStore | None = None,
) -> tuple[httpx.AsyncClient, InMemoryStore, StubOidcProvider]:
    key, jwk_n, jwk_e = rsa_keypair
    stub = StubOidcProvider(key=key, jwk_n=jwk_n, jwk_e=jwk_e)
    _set_auth_env(monkeypatch)
    monkeypatch.setattr(app_module, "OidcClient", lambda *, issuer, http_client: stub)
    if store is None:
        store = InMemoryStore()
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_module.create_app(store=store, ui_dir=None)),
        base_url="https://testserver",
        follow_redirects=False,
    )
    return client, store, stub


def _get(*, client: httpx.AsyncClient, path: str, follow_redirects: bool = False) -> httpx.Response:
    return asyncio.run(client.get(path, follow_redirects=follow_redirects))


def _post(
    *, client: httpx.AsyncClient, path: str, headers: dict[str, str] | None = None
) -> httpx.Response:
    return asyncio.run(client.post(path, headers=headers))


def _assert_problem(
    response: httpx.Response, *, status_code: int, title: str = "Invalid request"
) -> None:
    """Assert the complete RFC 7807 shape shared by every auth error."""
    assert response.status_code == status_code
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert set(body) == {"type", "title", "status", "detail"}
    assert body["type"] == "about:blank"
    assert body["title"] == title
    assert body["status"] == status_code
    assert isinstance(body["detail"], str)


def _assert_callback_rejection(
    *,
    response: httpx.Response,
    logs: list[MutableMapping[str, object]],
    status_code: int,
    reason: str,
) -> None:
    """Pin both the typed response and the exact callback rejection narration."""
    _assert_problem(response, status_code=status_code)
    assert any(
        entry["event"] == "auth.callback.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == reason
        for entry in logs
    )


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


def test_fail_closed_401_without_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without AUTH_ISSUER the auth routes exist and answer 401 problem+json."""
    for name in ("AUTH_ISSUER", "AUTH_CLIENT_ID", "AUTH_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(
            app=app_module.create_app(store=InMemoryStore(), ui_dir=None)
        ),
        base_url="https://testserver",
        follow_redirects=False,
    )
    for path in ("/v1/auth/login", "/v1/auth/callback?code=x&state=y", "/v1/auth/csrf"):
        response = _get(client=client, path=path)
        assert response.status_code == 401, path
        assert response.headers["content-type"].startswith("application/problem+json")
    response = _post(client=client, path="/v1/auth/logout")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")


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


def test_login_redirects_with_pkce(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """GET /v1/auth/login answers 303 to the IdP with state, nonce and S256 challenge."""
    client, _, stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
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


def test_login_discovery_failure_is_502_problem_json(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """An IdP discovery failure on login uses the documented 502 payload."""
    client, store, stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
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
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """A rare state collision is a typed conflict, never an overwrite or 500."""
    client, store, _stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)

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


def test_callback_creates_session_and_sets_cookie(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """A valid code+state yields a 303 to /ui/ and an HttpOnly session cookie."""
    client, store, stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
    query = _login_query(client=client, stub=stub)
    with capture_logs() as logs:
        response = _get(
            client=client, path=f"/v1/auth/callback?code=the-code&state={query['state'][0]}"
        )
    events = {entry["event"] for entry in logs}
    assert {
        "auth.code_exchanged",
        "auth.token_validated",
        "auth.session.created",
        "auth.callback.completed",
    } <= events
    assert all(entry["log_level"] == "debug" for entry in logs)
    assert response.status_code == 303
    assert response.headers["location"] == "/ui/"
    cookie = _cookie_header(response=response, name=SESSION_COOKIE)
    assert cookie.startswith(f"{SESSION_COOKIE}=")
    assert "HttpOnly" in cookie and "Secure" in cookie and "samesite=lax" in cookie.lower()
    cleared_binding = _cookie_header(response=response, name=LOGIN_BINDING_COOKIE)
    assert cleared_binding.startswith(f"{LOGIN_BINDING_COOKIE}=")
    assert f"Path={LOGIN_BINDING_COOKIE_PATH}" in cleared_binding
    session_id = cookie.split(";")[0].split("=", 1)[1]
    assert len(session_id) == SESSION_ID_LENGTH
    assert store.get_session(session_id=SessionId(session_id), now=datetime.now(UTC)) is not None


def test_callback_missing_binding_does_not_consume_the_transaction(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """A missing cookie fails before pop; restoring it permits the same callback."""
    client, _store, stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
    query = _login_query(client=client, stub=stub)
    binding = client.cookies.get(LOGIN_BINDING_COOKIE)
    assert binding is not None
    client.cookies.delete(LOGIN_BINDING_COOKIE)
    path = f"/v1/auth/callback?code=x&state={query['state'][0]}"
    with capture_logs() as logs:
        rejected = _get(client=client, path=path)
    _assert_problem(rejected, status_code=400)
    assert any(
        entry["event"] == "auth.callback.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "missing_browser_binding"
        for entry in logs
    )
    client.cookies.set(LOGIN_BINDING_COOKIE, binding)
    accepted = _get(client=client, path=path)
    assert accepted.status_code == 303


def test_callback_consumes_pending_login_from_another_app_instance(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """A second app instance can consume the login stored by the first one."""
    client, store, stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
    query = _login_query(client=client, stub=stub)
    second_client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_module.create_app(store=store, ui_dir=None)),
        base_url="https://testserver",
        follow_redirects=False,
    )
    binding = client.cookies.get(LOGIN_BINDING_COOKIE)
    assert binding is not None
    second_client.cookies.set(LOGIN_BINDING_COOKIE, binding)
    response = _get(
        client=second_client,
        path=f"/v1/auth/callback?code=x&state={query['state'][0]}",
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/ui/"


def test_callback_duplicate_session_id_is_409_problem_json(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """A public store collision maps to a narrated 409 instead of escaping as 500."""
    store = FailingSessionStore(error=DuplicateSessionError("duplicate session"))
    client, _, stub = _configured_client(
        monkeypatch=monkeypatch, rsa_keypair=rsa_keypair, store=store
    )
    query = _login_query(client=client, stub=stub)
    with capture_logs() as logs:
        response = _get(client=client, path=f"/v1/auth/callback?code=x&state={query['state'][0]}")
    _assert_callback_rejection(
        response=response, logs=logs, status_code=409, reason="duplicate_session"
    )


def test_callback_invalid_session_is_a_redacted_500(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """The typed store failure logs ERROR but never returns its raw message."""
    sentinel = "invalid-session-secret-sentinel"
    store = FailingSessionStore(error=InvalidSessionError(sentinel))
    client, _, stub = _configured_client(
        monkeypatch=monkeypatch, rsa_keypair=rsa_keypair, store=store
    )
    query = _login_query(client=client, stub=stub)
    with capture_logs() as logs:
        response = _get(client=client, path=f"/v1/auth/callback?code=x&state={query['state'][0]}")
    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json() == {
        "type": "about:blank",
        "title": "Internal server error",
        "status": 500,
        "detail": "An unexpected error occurred.",
    }
    assert any(
        entry["event"] == "auth.callback.failed"
        and entry["log_level"] == "error"
        and entry["reason"] == "invalid_session"
        and entry["error_type"] == "InvalidSessionError"
        for entry in logs
    )
    assert sentinel not in response.text
    assert all(sentinel not in str(entry) for entry in logs)


def test_callback_unknown_state_is_400_problem_json(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """An unknown or expired state answers 400 problem+json, not a 500."""
    client, _, _ = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
    client.cookies.set(LOGIN_BINDING_COOKIE, "unknown-binding")
    response = _get(client=client, path="/v1/auth/callback?code=x&state=nope")
    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/problem+json")


@pytest.mark.parametrize(
    ("path", "sentinel"),
    [
        ("/v1/auth/callback?state=missing-code-sentinel", "missing-code-sentinel"),
        ("/v1/auth/callback?code=missing-state-sentinel", "missing-state-sentinel"),
        ("/v1/auth/callback?error=access_denied&state=idp-secret", "idp-secret"),
    ],
)
def test_callback_validation_is_redacted(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair, path: str, sentinel: str
) -> None:
    """FastAPI validation failures never echo query or cookie input."""
    client, _store, _stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
    client.cookies.set(LOGIN_BINDING_COOKIE, "binding-sentinel")
    with capture_logs() as logs:
        response = _get(client=client, path=path)
    _assert_problem(response, status_code=422)
    assert response.json()["detail"] == "Request validation failed."
    assert all(value not in response.text for value in (sentinel, "binding-sentinel"))
    assert all(value not in str(logs) for value in (sentinel, "binding-sentinel"))
    assert [(entry["event"], entry["log_level"], entry["reason"]) for entry in logs] == [
        ("app.request.validation_rejected", "warning", "invalid_request")
    ]
    cleared_binding = _cookie_header(response=response, name=LOGIN_BINDING_COOKIE)
    assert f"Path={LOGIN_BINDING_COOKIE_PATH}" in cleared_binding


def test_callback_tampered_token_is_401(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """A token failing signature validation answers 401 and narrates its reason."""
    client, _, stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
    query = _login_query(client=client, stub=stub)
    stub.tampered = True
    with capture_logs() as logs:
        response = _get(client=client, path=f"/v1/auth/callback?code=x&state={query['state'][0]}")
    _assert_callback_rejection(
        response=response, logs=logs, status_code=401, reason="invalid_token"
    )


def _logged_in_client(
    *,
    monkeypatch: pytest.MonkeyPatch,
    rsa_keypair: RsaKeypair,
) -> tuple[httpx.AsyncClient, InMemoryStore, StubOidcProvider, str, str]:
    """Log in through the real flow; return client, store, stub, session id, CSRF token."""
    client, store, stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
    query = _login_query(client=client, stub=stub)
    callback = _get(client=client, path=f"/v1/auth/callback?code=x&state={query['state'][0]}")
    session_cookie = _cookie_header(response=callback, name=SESSION_COOKIE)
    session_id = session_cookie.split(";")[0].split("=", 1)[1]
    client.cookies.set(SESSION_COOKIE, session_id)
    csrf_response = _get(client=client, path="/v1/auth/csrf")
    assert csrf_response.status_code == 200
    return client, store, stub, session_id, csrf_response.json()["csrf_token"]


def test_logout_destroys_session_and_redirects(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """POST logout deletes the session and pins both RP-initiated parameters."""
    client, store, _stub, session_id, token = _logged_in_client(
        monkeypatch=monkeypatch, rsa_keypair=rsa_keypair
    )
    session = store.get_session(session_id=SessionId(session_id), now=datetime.now(UTC))
    assert session is not None
    with capture_logs() as logs:
        response = _post(client=client, path="/v1/auth/logout", headers={CSRF_HEADER: token})
    assert any(
        entry["event"] == "auth.logout.completed" and entry["log_level"] == "debug"
        for entry in logs
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith(DISCOVERY["end_session_endpoint"])
    query = parse_qs(urlparse(response.headers["location"]).query)
    assert query["id_token_hint"] == [str(session.id_token)]
    assert query["post_logout_redirect_uri"] == ["https://petrichor.linard.fr/ui/"]
    assert response.headers["set-cookie"].split(";")[0] in (
        f"{SESSION_COOKIE}=",
        f'{SESSION_COOKIE}=""',
    )
    assert store.get_session(session_id=SessionId(session_id), now=datetime.now(UTC)) is None


def test_logout_discovery_failure_is_502_problem_json(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """An IdP discovery failure on logout uses the documented 502 payload."""
    client, store, stub, session_id, token = _logged_in_client(
        monkeypatch=monkeypatch, rsa_keypair=rsa_keypair
    )
    stub.fail_discovery = True
    response = _post(client=client, path="/v1/auth/logout", headers={CSRF_HEADER: token})
    _assert_problem(response, status_code=502)
    assert store.get_session(session_id=SessionId(session_id), now=datetime.now(UTC)) is not None
    assert "set-cookie" not in response.headers


def test_logout_without_a_live_session_is_refused_before_discovery(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """A cookieless cross-site POST cannot reach the IdP logout endpoint."""
    client, _store, stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
    stub.fail_discovery = True
    with capture_logs() as logs:
        response = _post(client=client, path="/v1/auth/logout")
    _assert_problem(response, status_code=401)
    assert "location" not in response.headers
    assert any(
        entry["event"] == "auth.logout.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "no_live_session"
        for entry in logs
    )


def test_logout_get_is_not_allowed(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """GET logout is a typed 405 with Allow: POST and cannot destroy the session."""
    client, store, _stub, session_id, _token = _logged_in_client(
        monkeypatch=monkeypatch, rsa_keypair=rsa_keypair
    )
    response = _get(client=client, path="/v1/auth/logout")
    _assert_problem(response, status_code=405, title="Method Not Allowed")
    assert response.json() == {
        "type": "about:blank",
        "title": "Method Not Allowed",
        "status": 405,
        "detail": "Method Not Allowed",
    }
    assert response.headers["allow"] == "POST"
    assert store.get_session(session_id=SessionId(session_id), now=datetime.now(UTC)) is not None


def test_logout_without_csrf_header_is_refused(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """POST logout without the token header is 403 and the session survives."""
    client, store, _stub, session_id, _token = _logged_in_client(
        monkeypatch=monkeypatch, rsa_keypair=rsa_keypair
    )
    with capture_logs() as logs:
        response = _post(client=client, path="/v1/auth/logout")
    assert response.status_code == 403
    assert any(
        entry["event"] == "auth.logout.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "invalid_csrf"
        for entry in logs
    )
    assert store.get_session(session_id=SessionId(session_id), now=datetime.now(UTC)) is not None


def test_logout_with_wrong_csrf_token_is_refused(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """POST logout with a wrong token is 403 and the session survives."""
    client, store, _stub, session_id, _token = _logged_in_client(
        monkeypatch=monkeypatch, rsa_keypair=rsa_keypair
    )
    response = _post(client=client, path="/v1/auth/logout", headers={CSRF_HEADER: "forged"})
    assert response.status_code == 403
    assert store.get_session(session_id=SessionId(session_id), now=datetime.now(UTC)) is not None


def test_csrf_endpoint_requires_a_live_session(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """GET /v1/auth/csrf without a session cookie is a narrated 401 problem."""
    client, _store, _stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
    with capture_logs() as logs:
        response = _get(client=client, path="/v1/auth/csrf")
    _assert_problem(response, status_code=401)
    assert any(
        entry["event"] == "auth.csrf.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "no_live_session"
        for entry in logs
    )


def test_csrf_endpoint_narrates_success_without_logging_the_token(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """The success event is DEBUG and the returned credential never enters the logs."""
    client, _store, _stub, _session_id, token = _logged_in_client(
        monkeypatch=monkeypatch, rsa_keypair=rsa_keypair
    )
    with capture_logs() as logs:
        response = _get(client=client, path="/v1/auth/csrf")
    assert response.status_code == 200
    assert any(
        entry["event"] == "auth.csrf.issued" and entry["log_level"] == "debug" for entry in logs
    )
    assert all(token not in str(entry) for entry in logs)


def test_callback_code_exchange_failure_is_400(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """The external code-exchange port failure maps to a narrated 400."""
    client, _, stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
    query = _login_query(client=client, stub=stub)
    stub.fail_exchange = True
    with capture_logs() as logs:
        response = _get(client=client, path=f"/v1/auth/callback?code=x&state={query['state'][0]}")
    _assert_callback_rejection(
        response=response, logs=logs, status_code=400, reason="code_exchange"
    )


def test_callback_jwks_failure_is_502(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: RsaKeypair
) -> None:
    """The external JWKS port failure maps to a narrated 502."""
    client, _, stub = _configured_client(monkeypatch=monkeypatch, rsa_keypair=rsa_keypair)
    query = _login_query(client=client, stub=stub)
    stub.fail_jwks = True
    with capture_logs() as logs:
        response = _get(client=client, path=f"/v1/auth/callback?code=x&state={query['state'][0]}")
    _assert_callback_rejection(response=response, logs=logs, status_code=502, reason="discovery")


def test_problem_json_error_is_rendered_by_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    """ProblemJsonError renders as RFC 7807 problem+json through the product app's handler.

    The app under test is app_module.create_app itself: deleting or breaking
    the handler wired there turns this test red (500 instead of 401).
    """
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
    _assert_problem(response, status_code=401)
    assert response.json() == {
        "type": "about:blank",
        "title": "Invalid request",
        "status": 401,
        "detail": "auth not configured",
    }


def test_unexpected_error_is_a_redacted_problem_json_response() -> None:
    """An untyped failure returns the 500 contract without its secret or stack."""
    application = app_module.create_app(store=InMemoryStore(), ui_dir=None)
    sentinel = "unexpected-error-secret-sentinel"

    @application.get("/v1/auth/unexpected-test-failure")
    def unexpected_test_failure() -> None:
        raise RuntimeError(sentinel)

    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application, raise_app_exceptions=False),
        base_url="https://testserver",
        follow_redirects=False,
    )
    with capture_logs() as logs:
        response = _get(client=client, path="/v1/auth/unexpected-test-failure")
    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json() == {
        "type": "about:blank",
        "title": "Internal server error",
        "status": 500,
        "detail": "An unexpected error occurred.",
    }
    assert any(
        entry["event"] == "app.request.failed"
        and entry["log_level"] == "error"
        and entry["error_type"] == "RuntimeError"
        and entry["method"] == "GET"
        and entry["path"] == "/v1/auth/unexpected-test-failure"
        and entry["status_code"] == 500
        for entry in logs
    )
    assert all(sentinel not in str(entry) for entry in logs)
    assert all("Traceback" not in str(entry) for entry in logs)


def test_routes_register_on_bare_router() -> None:
    """register_auth_routes attaches the four endpoints with truthful methods."""
    router = APIRouter(prefix="/v1")
    store = InMemoryStore()
    register_auth_routes(router, sessions=store, pending=store)
    methods = {route.path: route.methods for route in router.routes if isinstance(route, APIRoute)}
    assert methods["/v1/auth/login"] == {"GET"}
    assert methods["/v1/auth/callback"] == {"GET"}
    assert methods["/v1/auth/csrf"] == {"GET"}
    assert methods["/v1/auth/logout"] == {"POST"}


def test_openapi_schema_exposes_the_documented_auth_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The generated schema names every auth route and its typed input contract."""
    _set_auth_env(monkeypatch)
    application = app_module.create_app(store=InMemoryStore(), ui_dir=None)
    schema = application.openapi()
    assert set(schema["paths"]["/v1/auth/login"]) == {"get"}
    assert set(schema["paths"]["/v1/auth/callback"]) == {"get"}
    assert set(schema["paths"]["/v1/auth/csrf"]) == {"get"}
    assert set(schema["paths"]["/v1/auth/logout"]) == {"post"}
    callback = schema["paths"]["/v1/auth/callback"]["get"]
    assert "422" in callback["responses"]
    assert any(
        parameter["name"] == LOGIN_BINDING_COOKIE and parameter["in"] == "cookie"
        for parameter in callback["parameters"]
    )
    parameters = schema["paths"]["/v1/auth/logout"]["post"]["parameters"]
    assert any(
        parameter["name"] == CSRF_HEADER and parameter["in"] == "header" for parameter in parameters
    )

"""Auth-route tests (RB-19): login/callback/logout wiring, cookie, fail-closed 401."""

import asyncio
import base64
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from structlog.testing import capture_logs

from petrichor.infrastructure.store.memory import InMemoryStore
from petrichor.infrastructure.web import app as app_module
from petrichor.infrastructure.web.auth_routes import register_auth_routes
from petrichor.infrastructure.web.review import ProblemJsonError
from petrichor.models.auth import (
    SESSION_COOKIE,
    ClientId,
    ClientSecret,
    CodeVerifier,
    RedirectUri,
    SessionId,
)
from petrichor.services.sessions import PendingLoginRegistry

ISSUER = "https://auth.example"

DISCOVERY = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/oauth/v2/authorize",
    "token_endpoint": f"{ISSUER}/oauth/v2/token",
    "jwks_uri": f"{ISSUER}/oauth/v2/keys",
    "end_session_endpoint": f"{ISSUER}/oauth/v2/logout",
    "introspection_endpoint": f"{ISSUER}/oauth/v2/introspect",
}


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


@pytest.fixture(scope="module")
def rsa_keypair() -> tuple[rsa.RSAPrivateKey, str, str]:
    """A dev-only RSA keypair; returns the key and its JWK n/e."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = key.public_key().public_numbers()
    return (
        key,
        _b64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
        _b64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
    )


def _make_id_token(key: rsa.RSAPrivateKey, *, nonce: str, tampered: bool = False) -> str:
    now = datetime.now(UTC)
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    payload = _b64url(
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
    sig_b64 = _b64url(signature)
    if tampered:
        sig_b64 = ("AA" if not sig_b64.startswith("AA") else "BB") + sig_b64[2:]
    return f"{header}.{payload}.{sig_b64}"


class StubOidcProvider:
    """In-memory OidcProvider: serves fixed discovery/JWKS and a signed id_token."""

    def __init__(self, key: rsa.RSAPrivateKey, jwk_n: str, jwk_e: str) -> None:
        """Bind the stub to the test signing key."""
        self._key = key
        self._jwk_n = jwk_n
        self._jwk_e = jwk_e
        self.nonce = ""
        self.tampered = False

    def discovery(self) -> dict[str, str]:
        """Serve the fixed discovery document."""
        return DISCOVERY

    def jwks(self) -> dict[str, object]:
        """Serve the test public key."""
        return {"keys": [{"alg": "RS256", "kty": "RSA", "n": self._jwk_n, "e": self._jwk_e}]}

    def exchange_code(
        self,
        *,
        code: str,
        code_verifier: CodeVerifier,
        redirect_uri: RedirectUri,
        client_id: ClientId,
        client_secret: ClientSecret,
    ) -> dict[str, object]:
        """Return a signed id_token bound to the nonce captured at login time."""
        return {"id_token": _make_id_token(self._key, nonce=self.nonce, tampered=self.tampered)}


def _set_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_ISSUER", ISSUER)
    monkeypatch.setenv("AUTH_CLIENT_ID", "petrichor-web")
    monkeypatch.setenv("AUTH_CLIENT_SECRET", "test-secret")


def _configured_client(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: tuple[rsa.RSAPrivateKey, str, str]
) -> tuple[httpx.AsyncClient, InMemoryStore, StubOidcProvider]:
    key, jwk_n, jwk_e = rsa_keypair
    stub = StubOidcProvider(key, jwk_n, jwk_e)
    _set_auth_env(monkeypatch)
    monkeypatch.setattr(app_module, "OidcClient", lambda *, issuer: stub)
    store = InMemoryStore()
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_module.create_app(store=store, ui_dir=None)),
        base_url="http://testserver",
        follow_redirects=False,
    )
    return client, store, stub


def _get(client: httpx.AsyncClient, path: str, *, follow_redirects: bool = False) -> httpx.Response:
    return asyncio.run(client.get(path, follow_redirects=follow_redirects))


def _login_query(client: httpx.AsyncClient, stub: StubOidcProvider) -> dict[str, list[str]]:
    login = _get(client, "/v1/auth/login")
    assert login.status_code == 303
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
        base_url="http://testserver",
        follow_redirects=False,
    )
    for path in ("/v1/auth/login", "/v1/auth/callback?code=x&state=y", "/v1/auth/logout"):
        response = _get(client, path)
        assert response.status_code == 401, path
        assert response.headers["content-type"].startswith("application/problem+json")


def test_login_redirects_with_pkce(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: tuple[rsa.RSAPrivateKey, str, str]
) -> None:
    """GET /v1/auth/login answers 303 to the IdP with state, nonce and S256 challenge."""
    client, _, stub = _configured_client(monkeypatch, rsa_keypair)
    with capture_logs() as logs:
        query = _login_query(client, stub)
    assert any(entry["event"] == "auth.login.started" for entry in logs)
    assert query["code_challenge_method"] == ["S256"]
    assert query["response_type"] == ["code"]
    assert query["state"]


def test_callback_creates_session_and_sets_cookie(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: tuple[rsa.RSAPrivateKey, str, str]
) -> None:
    """A valid code+state yields a 303 to /ui/ and an HttpOnly session cookie."""
    client, store, stub = _configured_client(monkeypatch, rsa_keypair)
    query = _login_query(client, stub)
    with capture_logs() as logs:
        response = _get(client, f"/v1/auth/callback?code=the-code&state={query['state'][0]}")
    assert any(entry["event"] == "auth.callback.completed" for entry in logs)
    assert response.status_code == 303
    assert response.headers["location"] == "/ui/"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=")
    assert "HttpOnly" in cookie and "Secure" in cookie and "samesite=lax" in cookie.lower()
    session_id = cookie.split(";")[0].split("=", 1)[1]
    assert store.get_session(session_id=SessionId(session_id), now=datetime.now(UTC)) is not None


def test_callback_unknown_state_is_400_problem_json(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: tuple[rsa.RSAPrivateKey, str, str]
) -> None:
    """An unknown or expired state answers 400 problem+json, not a 500."""
    client, _, _ = _configured_client(monkeypatch, rsa_keypair)
    response = _get(client, "/v1/auth/callback?code=x&state=nope")
    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/problem+json")


def test_callback_tampered_token_is_401(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: tuple[rsa.RSAPrivateKey, str, str]
) -> None:
    """A token failing signature validation answers 401 problem+json."""
    client, _, stub = _configured_client(monkeypatch, rsa_keypair)
    query = _login_query(client, stub)
    stub.tampered = True
    response = _get(client, f"/v1/auth/callback?code=x&state={query['state'][0]}")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")


def test_logout_destroys_session_and_redirects(
    monkeypatch: pytest.MonkeyPatch, rsa_keypair: tuple[rsa.RSAPrivateKey, str, str]
) -> None:
    """Logout deletes the server-side session, clears the cookie, 303s to the IdP."""
    client, store, stub = _configured_client(monkeypatch, rsa_keypair)
    query = _login_query(client, stub)
    callback = _get(client, f"/v1/auth/callback?code=x&state={query['state'][0]}")
    session_id = callback.headers["set-cookie"].split(";")[0].split("=", 1)[1]
    client.cookies.set(SESSION_COOKIE, session_id)
    with capture_logs() as logs:
        response = _get(client, "/v1/auth/logout")
    assert any(entry["event"] == "auth.logout.completed" and entry["had_session"] for entry in logs)
    assert response.status_code == 303
    assert response.headers["location"].startswith(DISCOVERY["end_session_endpoint"])
    assert response.headers["set-cookie"].split(";")[0] in (
        f"{SESSION_COOKIE}=",
        f'{SESSION_COOKIE}=""',
    )
    assert store.get_session(session_id=SessionId(session_id), now=datetime.now(UTC)) is None


def test_routes_register_on_bare_router() -> None:
    """register_auth_routes attaches the three endpoints to any APIRouter."""
    router = APIRouter(prefix="/v1")
    register_auth_routes(router, sessions=InMemoryStore(), pending=PendingLoginRegistry())
    paths = {route.path for route in router.routes if isinstance(route, APIRoute)}
    assert {"/v1/auth/login", "/v1/auth/callback", "/v1/auth/logout"} <= paths


def test_problem_json_error_is_rendered_by_handler() -> None:
    """ProblemJsonError renders as problem+json through the app's handler."""
    app = FastAPI()

    @app.exception_handler(ProblemJsonError)
    def _handler(_request: Request, exc: ProblemJsonError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"type": "about:blank", "title": "Error", "detail": exc.detail},
            media_type="application/problem+json",
        )

    router = APIRouter(prefix="/v1")
    register_auth_routes(router, sessions=InMemoryStore(), pending=PendingLoginRegistry())
    app.include_router(router)
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver", follow_redirects=False
    )
    response = _get(client, "/v1/auth/login")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")

"""Credentials middleware tests (RB-20): cookie, Bearer JWT, PAT introspection, bypass."""

import asyncio
import base64
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from structlog.testing import capture_logs

from petrichor.infrastructure.store.memory import InMemoryStore
from petrichor.infrastructure.web import app as app_module
from petrichor.models.auth import (
    REASON_AUTH_NOT_CONFIGURED,
    REASON_INVALID_BEARER_TOKEN,
    REASON_INVALID_SESSION,
    REASON_MISSING_CREDENTIALS,
    REASON_UNSUPPORTED_SCHEME,
    SESSION_TTL_SECONDS,
    ClientId,
    ClientSecret,
    CredentialKind,
    IdToken,
    IssuerUrl,
    SessionId,
    Subject,
    UnauthorizedError,
    WebSession,
)
from petrichor.services.credentials import DEV_BYPASS_SUBJECT, CredentialsService

NOW = datetime(2026, 12, 7, 12, 0, 0, tzinfo=UTC)
ISSUER = IssuerUrl("https://auth.example")
AUDIENCE = ClientId("petrichor-web")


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


def _access_token(key: rsa.RSAPrivateKey, *, aud: object = AUDIENCE, exp_delta: int = 3600) -> str:
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    payload = _b64url(
        json.dumps(
            {
                "iss": str(ISSUER),
                "aud": aud,
                "sub": "bob",
                "exp": int((NOW + timedelta(seconds=exp_delta)).timestamp()),
                "iat": int(NOW.timestamp()),
            }
        ).encode()
    )
    sig = _b64url(key.sign(f"{header}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256()))
    return f"{header}.{payload}.{sig}"


class StubProvider:
    """In-memory OidcProvider: fixed JWKS, controllable introspection."""

    def __init__(self, jwk_n: str, jwk_e: str) -> None:
        """Bind the stub to the test public key."""
        self._jwk_n = jwk_n
        self._jwk_e = jwk_e
        self.introspection_active = True

    def discovery(self) -> dict[str, str]:
        """Not used by the credentials service."""
        return {}

    def jwks(self) -> dict[str, object]:
        """Serve the test public key."""
        return {"keys": [{"alg": "RS256", "n": self._jwk_n, "e": self._jwk_e}]}

    def exchange_code(self, **kwargs: object) -> dict[str, object]:
        """Not used by the credentials service."""
        return {}

    def introspect(
        self, *, token: str, client_id: ClientId, client_secret: ClientSecret
    ) -> dict[str, object]:
        """Serve a controllable introspection result."""
        if self.introspection_active:
            return {"active": True, "sub": "pat-user"}
        return {"active": False}


def _service(
    store: InMemoryStore,
    provider: StubProvider | None,
    *,
    auth_disabled: bool = False,
    introspection: bool = True,
) -> CredentialsService:
    return CredentialsService(
        sessions=store,
        oidc_provider=provider,
        issuer=ISSUER if provider else None,
        audience=AUDIENCE if provider else None,
        introspection_client_id=ClientId("api-client") if introspection else None,
        introspection_client_secret=ClientSecret("api-secret") if introspection else None,
        auth_disabled=auth_disabled,
    )


def _store_with_session(store: InMemoryStore) -> SessionId:
    session_id = SessionId("sess-1")
    store.save_session(
        session=WebSession(
            session_id=session_id,
            subject=Subject("alice"),
            created_at=NOW,
            expires_at=NOW + timedelta(seconds=SESSION_TTL_SECONDS),
            id_token=IdToken("x.y.z"),
        )
    )
    return session_id


def test_missing_credentials_raises_typed_error() -> None:
    """No cookie and no header: missing_credentials."""
    service = _service(InMemoryStore(), None)
    with pytest.raises(UnauthorizedError) as excinfo:
        service.authenticate(session_cookie=None, authorization=None, now=NOW)
    assert excinfo.value.reason == REASON_MISSING_CREDENTIALS


def test_unsupported_scheme() -> None:
    """A non-Bearer Authorization header: unsupported_authorization_scheme."""
    service = _service(InMemoryStore(), None)
    with pytest.raises(UnauthorizedError) as excinfo:
        service.authenticate(session_cookie=None, authorization="Basic abc", now=NOW)
    assert excinfo.value.reason == REASON_UNSUPPORTED_SCHEME


def test_session_cookie_valid_and_invalid() -> None:
    """A live session cookie authenticates; an unknown one is invalid_session."""
    store = InMemoryStore()
    session_id = _store_with_session(store)
    service = _service(store, None)
    principal = service.authenticate(session_cookie=str(session_id), authorization=None, now=NOW)
    assert principal.subject == Subject("alice")
    assert principal.via is CredentialKind.SESSION_COOKIE
    with pytest.raises(UnauthorizedError) as excinfo:
        service.authenticate(session_cookie="nope", authorization=None, now=NOW)
    assert excinfo.value.reason == REASON_INVALID_SESSION


def test_bearer_jwt_valid_and_expired(
    rsa_keypair: tuple[rsa.RSAPrivateKey, str, str],
) -> None:
    """A valid RS256 access token authenticates; an expired one is rejected."""
    key, jwk_n, jwk_e = rsa_keypair
    service = _service(InMemoryStore(), StubProvider(jwk_n, jwk_e))
    principal = service.authenticate(
        session_cookie=None,
        authorization=f"Bearer {_access_token(key)}",
        now=NOW,
    )
    assert principal.subject == Subject("bob")
    assert principal.via is CredentialKind.BEARER_JWT
    with pytest.raises(UnauthorizedError) as excinfo:
        service.authenticate(
            session_cookie=None,
            authorization=f"Bearer {_access_token(key, exp_delta=-10)}",
            now=NOW,
        )
    assert excinfo.value.reason == REASON_INVALID_BEARER_TOKEN


def test_bearer_jwt_without_configuration(
    rsa_keypair: tuple[rsa.RSAPrivateKey, str, str],
) -> None:
    """JWT validation without an issuer configured: auth_not_configured, not a 500."""
    key, _, _ = rsa_keypair
    service = _service(InMemoryStore(), None)
    with pytest.raises(UnauthorizedError) as excinfo:
        service.authenticate(
            session_cookie=None, authorization=f"Bearer {_access_token(key)}", now=NOW
        )
    assert excinfo.value.reason == REASON_AUTH_NOT_CONFIGURED


def test_bearer_pat_via_introspection() -> None:
    """An opaque token is introspected: active PAT authenticates, inactive is rejected."""
    provider = StubProvider("n", "AQAB")
    service = _service(InMemoryStore(), provider)
    principal = service.authenticate(
        session_cookie=None, authorization="Bearer opaque-pat-token", now=NOW
    )
    assert principal.subject == Subject("pat-user")
    assert principal.via is CredentialKind.BEARER_PAT
    provider.introspection_active = False
    with pytest.raises(UnauthorizedError) as excinfo:
        service.authenticate(session_cookie=None, authorization="Bearer opaque-pat-token", now=NOW)
    assert excinfo.value.reason == REASON_INVALID_BEARER_TOKEN


def test_bearer_pat_without_introspection_configured() -> None:
    """Opaque token without introspection client: auth_not_configured."""
    provider = StubProvider("n", "AQAB")
    service = _service(InMemoryStore(), provider, introspection=False)
    with pytest.raises(UnauthorizedError) as excinfo:
        service.authenticate(session_cookie=None, authorization="Bearer opaque-pat-token", now=NOW)
    assert excinfo.value.reason == REASON_AUTH_NOT_CONFIGURED


def test_dev_bypass_returns_synthetic_principal() -> None:
    """AUTH_DISABLED=1 authenticates every request as the dev-bypass principal."""
    service = _service(InMemoryStore(), None, auth_disabled=True)
    with capture_logs() as logs:
        principal = service.authenticate(session_cookie=None, authorization=None, now=NOW)
    assert principal.subject == DEV_BYPASS_SUBJECT
    assert principal.via is CredentialKind.DEV_BYPASS
    assert any(entry["event"] == "credentials.dev_bypass" for entry in logs)


def _client(monkeypatch: pytest.MonkeyPatch, **env: str) -> httpx.AsyncClient:
    for name in (
        "AUTH_ISSUER",
        "AUTH_CLIENT_ID",
        "AUTH_CLIENT_SECRET",
        "AUTH_DISABLED",
        "PETRICHOR_ENV",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    app = app_module.create_app(store=InMemoryStore(), ui_dir=None)
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver", follow_redirects=False
    )


def _get(client: httpx.AsyncClient, path: str) -> httpx.Response:
    return asyncio.run(client.get(path))


def test_api_401_problem_json_without_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """A protected endpoint answers 401 problem+json and narrates the reason."""
    client = _client(monkeypatch)
    with capture_logs() as logs:
        response = _get(client, "/v1/review/verdicts")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["title"] == "Unauthorized"
    assert response.json()["reason"] == REASON_MISSING_CREDENTIALS
    assert any(
        entry["event"] == "api_request.unauthorized"
        and entry["reason"] == REASON_MISSING_CREDENTIALS
        for entry in logs
    )


def test_api_allowed_with_dev_bypass(monkeypatch: pytest.MonkeyPatch) -> None:
    """AUTH_DISABLED=1 lets the protected endpoint through with narration."""
    client = _client(monkeypatch, AUTH_DISABLED="1")
    with capture_logs() as logs:
        response = _get(client, "/v1/review/verdicts")
    assert response.status_code == 200
    assert any(
        entry["event"] == "api_request.authorized" and entry["via"] == "dev-bypass"
        for entry in logs
    )


def test_dev_bypass_refused_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """AUTH_DISABLED=1 with PETRICHOR_ENV=production: the app refuses to start."""
    monkeypatch.setenv("AUTH_DISABLED", "1")
    monkeypatch.setenv("PETRICHOR_ENV", "production")
    with pytest.raises(RuntimeError, match="AUTH_DISABLED"):
        app_module.create_app(store=InMemoryStore(), ui_dir=None)


def test_health_and_auth_stay_public(monkeypatch: pytest.MonkeyPatch) -> None:
    """No API is born unprotected, but health and the auth flow itself stay public."""
    client = _client(monkeypatch)
    assert _get(client, "/v1/health").status_code == 200
    assert _get(client, "/v1/auth/login").status_code == 401  # fail closed, not blocked

"""OidcClient HTTP-adapter tests (RB-19): real httpx execution via MockTransport."""

import json
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from collections.abc import Callable
import pytest

from petrichor.infrastructure.oidc_client import OidcClient
from petrichor.models.auth import (
    ClientId,
    ClientSecret,
    CodeExchangeError,
    CodeVerifier,
    DiscoveryError,
    IssuerUrl,
    RedirectUri,
)

ISSUER = IssuerUrl("https://auth.example")

DISCOVERY = {
    "issuer": "https://auth.example",
    "authorization_endpoint": "https://auth.example/oauth/v2/authorize",
    "token_endpoint": "https://auth.example/oauth/v2/token",
    "jwks_uri": "https://auth.example/oauth/v2/keys",
    "end_session_endpoint": "https://auth.example/oauth/v2/logout",
    "introspection_endpoint": "https://auth.example/oauth/v2/introspect",
}


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> OidcClient:
    return OidcClient(
        issuer=ISSUER, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )


def test_discovery_jwks_and_exchange_over_httpx() -> None:
    """discovery, jwks and exchange_code run through a real httpx request/response cycle."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        if request.url.path.endswith("keys"):
            return httpx.Response(200, json={"keys": [{"alg": "RS256", "n": "x", "e": "AQAB"}]})
        if request.url.path.endswith("token"):
            assert request.method == "POST"
            return httpx.Response(200, json={"id_token": "header.payload.sig", "access_token": "a"})
        return httpx.Response(404)

    client = _client(handler)
    assert client.discovery()["token_endpoint"] == DISCOVERY["token_endpoint"]
    assert client.discovery()["token_endpoint"] == DISCOVERY["token_endpoint"]  # cached
    assert len([u for u in seen if "openid-configuration" in u]) == 1
    jwks = client.jwks()
    keys = jwks["keys"]
    assert isinstance(keys, list) and keys[0]["alg"] == "RS256"
    tokens = client.exchange_code(
        code="the-code",
        code_verifier=CodeVerifier("verifier"),
        redirect_uri=RedirectUri("https://petrichor.example/v1/auth/callback"),
        client_id=ClientId("petrichor-web"),
        client_secret=ClientSecret("secret"),
    )
    assert tokens["id_token"] == "header.payload.sig"  # noqa: S105 - JSON field name


def test_discovery_http_error_raises_typed_error() -> None:
    """A failing discovery endpoint surfaces as DiscoveryError, not a raw httpx error."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    with pytest.raises(DiscoveryError):
        _client(handler).discovery()


def test_discovery_missing_field_raises_typed_error() -> None:
    """A discovery document without jwks_uri is rejected at the boundary."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"issuer": "https://auth.example"})

    with pytest.raises(DiscoveryError):
        _client(handler).discovery()


def test_exchange_http_error_raises_code_exchange_error() -> None:
    """A rejected code exchange surfaces as CodeExchangeError."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        return httpx.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(CodeExchangeError):
        _client(handler).exchange_code(
            code="bad",
            code_verifier=CodeVerifier("verifier"),
            redirect_uri=RedirectUri("https://petrichor.example/v1/auth/callback"),
            client_id=ClientId("petrichor-web"),
            client_secret=ClientSecret("secret"),
        )


def test_discovery_payload_is_parsed() -> None:
    """The well-known document is JSON-parsed, not string-matched."""
    payload = json.dumps(DISCOVERY)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=payload.encode())

    assert _client(handler).discovery()["issuer"] == "https://auth.example"

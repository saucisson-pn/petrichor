"""OidcClient HTTP-adapter tests (RB-19): real httpx execution via MockTransport."""

import json
from typing import TYPE_CHECKING
from urllib.parse import parse_qs

import httpx
from structlog.testing import capture_logs

if TYPE_CHECKING:
    from collections.abc import Callable
import pytest

from petrichor.infrastructure.oidc_client import OidcClient
from petrichor.models.auth import (
    AuthorizationCode,
    ClientId,
    ClientSecret,
    CodeExchangeError,
    CodeVerifier,
    DiscoveryError,
    IdToken,
    IssuerUrl,
    JsonWebKey,
    JwkExponent,
    JwkModulus,
    RedirectUri,
)

ISSUER = IssuerUrl("https://auth.example")

DISCOVERY = {
    "issuer": "https://auth.example",
    "authorization_endpoint": "https://auth.example/oauth/v2/authorize",
    "token_endpoint": "https://auth.example/oauth/v2/token",
    "jwks_uri": "https://auth.example/oauth/v2/keys",
    "end_session_endpoint": "https://auth.example/oauth/v2/logout",
}


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> OidcClient:
    return OidcClient(
        issuer=ISSUER, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )


def _exchange(client: OidcClient, *, code: str = "the-code") -> IdToken:
    return client.exchange_code(
        code=AuthorizationCode(code),
        code_verifier=CodeVerifier("verifier"),
        redirect_uri=RedirectUri("https://petrichor.example/v1/auth/callback"),
        client_id=ClientId("petrichor-web"),
        client_secret=ClientSecret("secret"),
    )


def test_discovery_jwks_and_exchange_over_httpx() -> None:
    """discovery, jwks and exchange_code run through a real httpx request/response cycle."""
    seen: list[str] = []
    token_forms: list[dict[str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        if request.url.path.endswith("keys"):
            return httpx.Response(200, json={"keys": [{"alg": "RS256", "n": "x", "e": "AQAB"}]})
        if request.url.path.endswith("token"):
            assert request.method == "POST"
            token_forms.append(parse_qs(request.content.decode()))
            return httpx.Response(200, json={"id_token": "header.payload.sig", "access_token": "a"})
        return httpx.Response(404)

    client = _client(handler)
    assert client.discovery().token_endpoint == DISCOVERY["token_endpoint"]
    assert client.discovery().token_endpoint == DISCOVERY["token_endpoint"]  # cached
    assert len([u for u in seen if "openid-configuration" in u]) == 1
    jwks = client.jwks()
    assert len(jwks.keys) == 1 and jwks.keys[0].alg == "RS256"
    assert _exchange(client) == "header.payload.sig"
    assert token_forms[0] == {
        "grant_type": ["authorization_code"],
        "code": ["the-code"],
        "redirect_uri": ["https://petrichor.example/v1/auth/callback"],
        "client_id": ["petrichor-web"],
        "client_secret": ["secret"],
        "code_verifier": ["verifier"],
    }


def test_jwks_ignores_unconsumed_key_algorithms() -> None:
    """A mixed JWKS keeps the consumed RS256 key and ignores an ES256 key."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        return httpx.Response(
            200,
            json={
                "keys": [
                    {"alg": "RS256", "n": "modulus", "e": "AQAB"},
                    {"alg": "ES256", "crv": "P-256", "x": "x", "y": "y"},
                ]
            },
        )

    keys = _client(handler).jwks().keys
    assert keys == (
        JsonWebKey(
            alg="RS256",
            n=JwkModulus("modulus"),
            e=JwkExponent("AQAB"),
        ),
    )


def test_jwks_rejects_a_key_without_algorithm() -> None:
    """An alg-less key is rejected instead of being silently discarded."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        return httpx.Response(200, json={"keys": [{"kty": "RSA", "n": "x", "e": "AQAB"}]})

    with capture_logs() as logs, pytest.raises(DiscoveryError, match="alg"):
        _client(handler).jwks()
    assert any(
        entry["event"] == "oidc.jwks.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "invalid_rsa_key"
        for entry in logs
    )
    assert all(entry["event"] != "oidc.jwks.fetched" for entry in logs)


def test_jwks_rejects_an_empty_rs256_key_set() -> None:
    """A JWKS with no usable RS256 key fails before narrating success."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        return httpx.Response(
            200, json={"keys": [{"alg": "ES256", "crv": "P-256", "x": "x", "y": "y"}]}
        )

    with capture_logs() as logs, pytest.raises(DiscoveryError, match="no usable RS256 key"):
        _client(handler).jwks()
    assert any(
        entry["event"] == "oidc.jwks.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "missing_keys"
        for entry in logs
    )
    assert all(entry["event"] != "oidc.jwks.fetched" for entry in logs)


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


def test_discovery_url_keeps_path_bearing_issuer() -> None:
    """OIDC Discovery section 4.3: the well-known segment sits between host and path."""
    seen: list[str] = []

    for issuer in ("https://auth.example/tenant", "https://auth.example/tenant/"):
        # The document issuer must match the configured issuer exactly
        # (OIDC Discovery 4.3), trailing slash included.
        document = {**DISCOVERY, "issuer": issuer}

        def handler(request: httpx.Request, document: dict[str, str] = document) -> httpx.Response:
            seen.append(str(request.url))
            return httpx.Response(200, json=document)

        client = OidcClient(
            issuer=IssuerUrl(issuer),
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        client.discovery()
    assert seen == [
        "https://auth.example/.well-known/openid-configuration/tenant",
        "https://auth.example/.well-known/openid-configuration/tenant",
    ]


def test_discovery_rejects_a_mismatched_issuer() -> None:
    """OIDC Discovery 4.3: a document naming another issuer is refused, typed."""
    mismatched = {**DISCOVERY, "issuer": "https://evil.example"}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=mismatched)

    with pytest.raises(DiscoveryError):
        _client(handler).discovery()


def test_discovery_rejects_non_json_constants() -> None:
    """NaN is not JSON and the rejection is narrated at WARNING."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"issuer":NaN}')

    with capture_logs() as logs, pytest.raises(DiscoveryError):
        _client(handler).discovery()
    assert any(
        entry["event"] == "oidc.discovery.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "invalid_json"
        for entry in logs
    )


def test_adapter_warning_reason_does_not_contain_payload_or_exception_text() -> None:
    """Only a stable rejection category crosses into the structured WARNING fields."""
    sentinel = "adapter-secret-sentinel"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=f'{{"issuer":"{sentinel}",}}'.encode())

    with capture_logs() as logs, pytest.raises(DiscoveryError):
        _client(handler).discovery()
    assert any(
        entry["event"] == "oidc.discovery.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "invalid_json"
        for entry in logs
    )
    assert all(sentinel not in str(entry) for entry in logs)


def test_discovery_rejects_a_non_object_payload() -> None:
    """A top-level JSON array is refused with the typed error, never a raw AttributeError."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=["not", "an", "object"])

    with pytest.raises(DiscoveryError):
        _client(handler).discovery()


def test_jwks_rejects_a_non_object_payload() -> None:
    """A top-level JSON array from the JWKS endpoint is refused, typed."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        return httpx.Response(200, json=["not", "an", "object"])

    with pytest.raises(DiscoveryError):
        _client(handler).jwks()


def test_jwks_rejects_a_missing_keys_list() -> None:
    """A JWKS object without a keys list is refused at the boundary."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        return httpx.Response(200, json={"unexpected": True})

    with pytest.raises(DiscoveryError):
        _client(handler).jwks()


def test_exchange_http_error_raises_code_exchange_error() -> None:
    """A rejected code exchange surfaces as CodeExchangeError."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        return httpx.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(CodeExchangeError):
        _exchange(_client(handler), code="bad")


def test_exchange_rejects_a_non_object_payload() -> None:
    """A top-level JSON array from the token endpoint is refused, typed."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        return httpx.Response(200, json=["not", "an", "object"])

    with pytest.raises(CodeExchangeError):
        _exchange(_client(handler))


def test_exchange_rejects_non_json_constants() -> None:
    """A NaN token response is rejected with its typed error and WARNING event."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        return httpx.Response(200, content=b'{"id_token":NaN}')

    with capture_logs() as logs, pytest.raises(CodeExchangeError):
        _exchange(_client(handler))
    assert any(
        entry["event"] == "oidc.code_exchange.rejected" and entry["log_level"] == "warning"
        for entry in logs
    )


def test_exchange_rejects_a_missing_id_token() -> None:
    """A token response without a string id_token is refused at the boundary."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        return httpx.Response(200, json={"access_token": "a"})

    with pytest.raises(CodeExchangeError):
        _exchange(_client(handler))


def test_discovery_payload_is_parsed() -> None:
    """The well-known document is JSON-parsed, not string-matched."""
    payload = json.dumps(DISCOVERY)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=payload.encode())

    assert _client(handler).discovery().issuer == "https://auth.example"


def test_adapter_sections_narrate_debug_events() -> None:
    """Adapter sections narrate DEBUG without leaking any exact credential value."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=DISCOVERY)
        if request.url.path.endswith("keys"):
            return httpx.Response(200, json={"keys": [{"alg": "RS256", "n": "x", "e": "AQAB"}]})
        return httpx.Response(
            200,
            json={
                "id_token": "header.payload.signature-sentinel",
                "access_token": "access-token-sentinel",
            },
        )

    client = _client(handler)
    with capture_logs() as logs:
        client.discovery()
        client.discovery()  # cached
        client.jwks()
        client.exchange_code(
            code=AuthorizationCode("authorization-code-sentinel"),
            code_verifier=CodeVerifier("code-verifier-sentinel"),
            redirect_uri=RedirectUri("https://petrichor.example/v1/auth/callback"),
            client_id=ClientId("petrichor-web"),
            client_secret=ClientSecret("client-secret-sentinel"),
        )
    events = [entry["event"] for entry in logs]
    assert events == [
        "oidc.discovery.fetched",
        "oidc.discovery.cached",
        "oidc.discovery.cached",
        "oidc.jwks.fetched",
        "oidc.discovery.cached",
        "oidc.code_exchanged",
    ]
    fetched = next(entry for entry in logs if entry["event"] == "oidc.discovery.fetched")
    assert fetched["issuer"] == "https://auth.example"
    jwks_event = next(entry for entry in logs if entry["event"] == "oidc.jwks.fetched")
    assert jwks_event["key_count"] == 1
    credential_values = (
        "authorization-code-sentinel",
        "code-verifier-sentinel",
        "client-secret-sentinel",
        "header.payload.signature-sentinel",
        "access-token-sentinel",
    )
    assert all(value not in str(entry) for entry in logs for value in credential_values)

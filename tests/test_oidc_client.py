"""OidcClient discovery tests (RB-19): real httpx execution via MockTransport."""

import json
from typing import TYPE_CHECKING

import httpx
import pytest
from structlog.testing import capture_logs

if TYPE_CHECKING:
    from collections.abc import Callable

from petrichor.infrastructure.oidc_client import OidcClient
from petrichor.models.auth import DiscoveryError, IssuerUrl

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


def test_discovery_payload_is_parsed() -> None:
    """The well-known document is JSON-parsed, not string-matched."""
    payload = json.dumps(DISCOVERY)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=payload.encode())

    assert _client(handler).discovery().issuer == "https://auth.example"

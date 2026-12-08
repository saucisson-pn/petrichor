"""OIDC provider adapter (RB-19): discovery, JWKS and code exchange over HTTP."""

import json
from typing import cast
from urllib.parse import urljoin

import httpx

from petrichor.models.auth import (
    ClientId,
    ClientSecret,
    CodeExchangeError,
    CodeVerifier,
    DiscoveryError,
    IntrospectionError,
    IssuerUrl,
    RedirectUri,
)

WELL_KNOWN = "/.well-known/openid-configuration"

HTTP_TIMEOUT_SECONDS = 10.0
"""Timeout for IdP HTTP calls (discovery, JWKS, token endpoint)."""


def _get_str(document: dict[str, object], key: str, *, what: str) -> str:
    """Extract a required string field from an external JSON document."""
    value = document.get(key)
    if not isinstance(value, str):
        raise DiscoveryError(f"{what}: missing or non-string field {key!r}")
    return value


class OidcClient:
    """Talks to the IdP: discovery document, JWKS, token endpoint."""

    def __init__(self, *, issuer: IssuerUrl, http_client: httpx.Client | None = None) -> None:
        """Bind the client to an issuer; an optional httpx client is injected in tests."""
        self._issuer = issuer
        self._http = http_client or httpx.Client(timeout=HTTP_TIMEOUT_SECONDS)
        self._discovery: dict[str, str] | None = None

    def discovery(self) -> dict[str, str]:
        """Fetch (and cache) the issuer's discovery document."""
        if self._discovery is None:
            url = urljoin(self._issuer, WELL_KNOWN)
            try:
                response = self._http.get(url)
                response.raise_for_status()
                # Justification: untrusted external JSON; every field consumed below is
                # extracted through _get_str, which validates presence and type.
                raw = cast("dict[str, object]", json.loads(response.text))
                self._discovery = {
                    key: _get_str(raw, key, what="discovery document")
                    for key in (
                        "issuer",
                        "authorization_endpoint",
                        "token_endpoint",
                        "jwks_uri",
                        "end_session_endpoint",
                        "introspection_endpoint",
                    )
                }
            except (httpx.HTTPError, json.JSONDecodeError) as error:
                raise DiscoveryError(f"discovery failed for {self._issuer}: {error}") from error
        return self._discovery

    def jwks(self) -> dict[str, object]:
        """Fetch the JWKS from the discovery's jwks_uri."""
        uri = self.discovery()["jwks_uri"]
        try:
            response = self._http.get(uri)
            response.raise_for_status()
            # Justification: untrusted external JSON; the keys list is validated where
            # consumed (auth_routes extracts RS256 n/e as strings or raises).
            return cast("dict[str, object]", json.loads(response.text))
        except (httpx.HTTPError, json.JSONDecodeError) as error:
            raise DiscoveryError(f"jwks fetch failed: {error}") from error

    def exchange_code(
        self,
        *,
        code: str,
        code_verifier: CodeVerifier,
        redirect_uri: RedirectUri,
        client_id: ClientId,
        client_secret: ClientSecret,
    ) -> dict[str, object]:
        """Exchange the authorization code at the token endpoint."""
        token_endpoint = self.discovery()["token_endpoint"]
        try:
            response = self._http.post(
                token_endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code_verifier": code_verifier,
                },
            )
            response.raise_for_status()
            # Justification: untrusted external JSON; the id_token field is validated
            # as a string by the caller before use.
            return cast("dict[str, object]", json.loads(response.text))
        except (httpx.HTTPError, json.JSONDecodeError) as error:
            raise CodeExchangeError(f"code exchange failed: {error}") from error

    def introspect(
        self,
        *,
        token: str,
        client_id: ClientId,
        client_secret: ClientSecret,
    ) -> dict[str, object]:
        """Introspect a token at the issuer's introspection endpoint (RFC 7662)."""
        endpoint = self.discovery()["introspection_endpoint"]
        try:
            response = self._http.post(
                endpoint,
                data={
                    "token": token,
                    "client_id": client_id,
                    "client_secret": client_secret,
                },
            )
            response.raise_for_status()
            # Justification: untrusted external JSON; the active/sub fields are
            # validated by the caller before use.
            return cast("dict[str, object]", json.loads(response.text))
        except (httpx.HTTPError, json.JSONDecodeError) as error:
            raise IntrospectionError(f"introspection failed: {error}") from error

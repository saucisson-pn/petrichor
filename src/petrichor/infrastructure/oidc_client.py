"""OIDC provider adapter (RB-19): discovery, JWKS and code exchange over HTTP."""

import json
from typing import cast
from urllib.parse import urljoin

import httpx

from petrichor.models.auth import ClientId, CodeExchangeError, DiscoveryError, IssuerUrl

WELL_KNOWN = "/.well-known/openid-configuration"


class OidcClient:
    """Talks to the IdP: discovery document, JWKS, token endpoint."""

    def __init__(self, *, issuer: IssuerUrl, http_client: httpx.Client | None = None) -> None:
        """Bind the client to an issuer; an optional httpx client is injected in tests."""
        self._issuer = issuer
        self._http = http_client or httpx.Client(timeout=10.0)
        self._discovery: dict[str, str] | None = None

    def discovery(self) -> dict[str, str]:
        """Fetch (and cache) the issuer's discovery document."""
        if self._discovery is None:
            url = urljoin(self._issuer, WELL_KNOWN)
            try:
                response = self._http.get(url)
                response.raise_for_status()
                self._discovery = json.loads(response.text)
            except (httpx.HTTPError, json.JSONDecodeError, KeyError) as error:
                raise DiscoveryError(f"discovery failed for {self._issuer}: {error}") from error
        return self._discovery

    def jwks(self) -> dict[str, object]:
        """Fetch the JWKS from the discovery's jwks_uri."""
        uri = self.discovery()["jwks_uri"]
        try:
            response = self._http.get(uri)
            response.raise_for_status()
            return cast("dict[str, object]", json.loads(response.text))
        except (httpx.HTTPError, json.JSONDecodeError, KeyError) as error:
            raise DiscoveryError(f"jwks fetch failed: {error}") from error

    def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
        client_id: ClientId,
        client_secret: str,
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
            return cast("dict[str, object]", json.loads(response.text))
        except (httpx.HTTPError, json.JSONDecodeError, KeyError) as error:
            raise CodeExchangeError(f"code exchange failed: {error}") from error

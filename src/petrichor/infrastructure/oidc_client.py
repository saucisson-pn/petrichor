"""OIDC provider adapter (RB-19): discovery over HTTP.

External JSON is parsed into domain types at this boundary
(parse-don't-validate): no raw dict and no cast corridor crosses the port.
"""

import json
from typing import NoReturn
from urllib.parse import urlsplit

import httpx
import structlog

from petrichor.models.auth import (
    AuthError,
    DiscoveryDocument,
    DiscoveryError,
    DiscoveryUrl,
    EndpointUrl,
    IssuerUrl,
)

WELL_KNOWN = "/.well-known/openid-configuration"
HTTP_TIMEOUT_SECONDS = 10.0
"""Timeout for IdP HTTP calls (discovery, JWKS, token endpoint)."""

logger = structlog.get_logger(__name__)


def _well_known_url(*, issuer: IssuerUrl) -> DiscoveryUrl:
    """Build the discovery URL per OIDC Discovery section 4.3.

    The well-known segment is inserted between the host and the issuer
    path, so a path-bearing issuer keeps its path (a terminating slash
    is removed first).
    """
    parts = urlsplit(issuer)
    path = parts.path.rstrip("/")
    return DiscoveryUrl(f"{parts.scheme}://{parts.netloc}{WELL_KNOWN}{path}")


def _reject_json_constant(constant: str) -> NoReturn:
    """Refuse the NaN/Infinity extensions that Python otherwise accepts."""
    raise ValueError(f"invalid JSON constant: {constant}")


def _auth_failure(
    *,
    error_type: type[AuthError],
    event: str,
    reason: str,
    detail: str,
    cause: Exception | None = None,
) -> NoReturn:
    """Narrate a safe rejection category, then raise the typed error."""
    logger.warning(event, reason=reason)
    error = error_type(detail)
    if cause is not None:
        raise error from cause
    raise error


def _parse_json_object(
    *, text: str, what: str, error: type[AuthError], event: str
) -> dict[str, object]:
    """Parse strict external JSON and require a top-level object."""
    try:
        payload = json.loads(text, parse_constant=_reject_json_constant)
    except ValueError as parse_error:
        _auth_failure(
            error_type=error,
            event=event,
            reason="invalid_json",
            detail=f"{what}: non-JSON payload: {parse_error}",
            cause=parse_error,
        )
    if not isinstance(payload, dict):
        _auth_failure(
            error_type=error,
            event=event,
            reason="not_an_object",
            detail=f"{what}: top-level JSON is not an object",
        )
    return payload


def _get_str(*, document: dict[str, object], key: str, what: str, event: str) -> str:
    """Extract a required string field from an external JSON document."""
    value = document.get(key)
    if not isinstance(value, str):
        _auth_failure(
            error_type=DiscoveryError,
            event=event,
            reason="missing_field",
            detail=f"{what}: missing or non-string field {key!r}",
        )
    return value


class OidcClient:
    """Talks to the IdP discovery document."""

    def __init__(self, *, issuer: IssuerUrl, http_client: httpx.Client) -> None:
        """Bind the client to an issuer; the HTTP client is injected (composition root)."""
        self._issuer = issuer
        self._http = http_client
        self._discovery: DiscoveryDocument | None = None

    def discovery(self) -> DiscoveryDocument:
        """Fetch (and cache) the issuer's discovery document, parsed at the boundary."""
        if self._discovery is None:
            url = _well_known_url(issuer=self._issuer)
            try:
                response = self._http.get(url)
                response.raise_for_status()
            except httpx.HTTPError as error:
                _auth_failure(
                    error_type=DiscoveryError,
                    event="oidc.discovery.rejected",
                    reason="http_error",
                    detail=f"discovery failed for {self._issuer}: {error}",
                    cause=error,
                )
            raw = _parse_json_object(
                text=response.text,
                what="discovery document",
                error=DiscoveryError,
                event="oidc.discovery.rejected",
            )
            issuer = _get_str(
                document=raw,
                key="issuer",
                what="discovery document",
                event="oidc.discovery.rejected",
            )
            if issuer != str(self._issuer):
                _auth_failure(
                    error_type=DiscoveryError,
                    event="oidc.discovery.rejected",
                    reason="issuer_mismatch",
                    detail=(
                        "discovery issuer mismatch: document names"
                        f" {issuer!r}, configured {str(self._issuer)!r}"
                        " (OIDC Discovery section 4.3)"
                    ),
                )
            self._discovery = DiscoveryDocument(
                issuer=IssuerUrl(issuer),
                authorization_endpoint=EndpointUrl(
                    _get_str(
                        document=raw,
                        key="authorization_endpoint",
                        what="discovery document",
                        event="oidc.discovery.rejected",
                    )
                ),
                token_endpoint=EndpointUrl(
                    _get_str(
                        document=raw,
                        key="token_endpoint",
                        what="discovery document",
                        event="oidc.discovery.rejected",
                    )
                ),
                jwks_uri=EndpointUrl(
                    _get_str(
                        document=raw,
                        key="jwks_uri",
                        what="discovery document",
                        event="oidc.discovery.rejected",
                    )
                ),
                end_session_endpoint=EndpointUrl(
                    _get_str(
                        document=raw,
                        key="end_session_endpoint",
                        what="discovery document",
                        event="oidc.discovery.rejected",
                    )
                ),
            )
            logger.debug("oidc.discovery.fetched", issuer=str(self._issuer))
        else:
            logger.debug("oidc.discovery.cached")
        return self._discovery

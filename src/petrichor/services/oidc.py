"""OIDC core logic (RB-19): PKCE, RS256, claims, and endpoint helpers. Pure."""

import base64
import binascii
import hashlib
import json
from collections.abc import Callable  # noqa: TC003 - public annotations resolve at runtime
from datetime import datetime  # noqa: TC003 - public annotations resolve at runtime
from typing import NoReturn, cast
from urllib.parse import urlencode, urlsplit, urlunsplit

import structlog

from petrichor.models.auth import (
    JWT_ALGORITHM,
    AuthorizationUrl,
    ClientId,
    CodeChallenge,
    CodeVerifier,
    EndpointUrl,
    EndSessionUrl,
    IdToken,
    IdTokenClaims,
    InvalidPendingLoginError,
    InvalidTokenError,
    IssuerUrl,
    JwkExponent,
    JwkModulus,
    Nonce,
    NumericDate,
    RedirectUri,
    State,
    Subject,
)

PKCE_VERIFIER_BYTES = 32
"""32 random bytes -> 43-char base64url verifier (RFC 7636)."""

JWT_SEGMENT_COUNT = 3
"""A compact JWS has exactly three segments."""

SHA256_DIGEST_INFO_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
"""DER DigestInfo prefix for SHA-256 (RFC 8017 PKCS#1 v1.5)."""

PKCS1_V1_5_PREFIX = b"\x00\x01"
"""The encoded-message block type prefix for a signature (RFC 8017)."""

PKCS1_V1_5_PADDING_BYTE = b"\xff"
"""The padding octet for a PKCS#1 v1.5 signature block."""

PKCS1_V1_5_SEPARATOR_BYTE = b"\x00"
"""The octet separating padding from the DER DigestInfo value."""

PKCS1_V1_5_OVERHEAD_BYTES = len(PKCS1_V1_5_PREFIX) + len(PKCS1_V1_5_SEPARATOR_BYTE)
"""Prefix and separator octets outside the padding and DigestInfo value."""

PKCS1_V1_5_MINIMUM_PADDING_BYTES = 8
"""Minimum padding length required by RFC 8017 section 9.2."""

IAT_CLOCK_SKEW_SECONDS = 60
"""Tolerance for iat slightly in the future (NTP skew)."""

CODE_CHALLENGE_METHOD = "S256"
"""The PKCE challenge method (RFC 7636)."""

RESPONSE_TYPE_CODE = "code"
"""The OAuth authorization-code response type (RFC 6749)."""

REQUESTED_SCOPE = "openid profile email"
"""The claims the app requests in the authorization request."""

BASE64URL_ALPHABET = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
"""The unpadded base64url alphabet allowed in compact JWS segments."""

logger = structlog.get_logger(__name__)


def _reject_token(*, event: str, detail: str, cause: Exception | None = None) -> NoReturn:
    """Narrate a rejected credential payload, then raise the typed domain error."""
    logger.warning(event, detail=detail)
    error = InvalidTokenError(detail)
    if cause is not None:
        raise error from cause
    raise error


def _base64url_decode(data: str) -> bytes:
    """Decode unpadded base64url, rejecting every non-alphabet byte."""
    if len(data) % 4 == 1 or any(character not in BASE64URL_ALPHABET for character in data):
        _reject_token(event="oidc.base64url.rejected", detail="malformed base64url segment")
    try:
        return base64.b64decode(data + "=" * (-len(data) % 4), altchars=b"-_", validate=True)
    except (ValueError, binascii.Error) as error:
        _reject_token(
            event="oidc.base64url.rejected",
            detail=f"malformed base64url segment: {error}",
            cause=error,
        )


def _base64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _reject_json_constant(constant: str) -> NoReturn:
    """Refuse the NaN/Infinity extensions that Python otherwise accepts."""
    raise ValueError(f"invalid JSON constant: {constant}")


def _decode_json_segment(*, segment: str, event: str, detail: str) -> object:
    """Decode one strict JSON segment and narrate every rejection."""
    try:
        return json.loads(_base64url_decode(segment), parse_constant=_reject_json_constant)
    except ValueError as error:
        _reject_token(event=event, detail=detail, cause=error)


def _entropy_bytes(*, entropy: Callable[[], bytes]) -> bytes:
    """Return exactly the entropy length required by PKCE, state, and nonce."""
    random_bytes = entropy()
    if len(random_bytes) != PKCE_VERIFIER_BYTES:
        raise InvalidPendingLoginError(
            f"OIDC entropy must contain exactly {PKCE_VERIFIER_BYTES} bytes"
        )
    return random_bytes


def generate_code_verifier(*, entropy: Callable[[], bytes]) -> CodeVerifier:
    """Generate a PKCE code verifier; the entropy source is injected at the boundary."""
    return CodeVerifier(_base64url_encode(_entropy_bytes(entropy=entropy)))


def code_challenge_s256(*, code_verifier: CodeVerifier) -> CodeChallenge:
    """Derive the S256 code challenge from the verifier (RFC 7636)."""
    return CodeChallenge(_base64url_encode(hashlib.sha256(code_verifier.encode()).digest()))


def generate_state(*, entropy: Callable[[], bytes]) -> State:
    """Generate the anti-CSRF state parameter; entropy injected at the boundary."""
    return State(_base64url_encode(_entropy_bytes(entropy=entropy)))


def generate_nonce(*, entropy: Callable[[], bytes]) -> Nonce:
    """Generate the OIDC nonce; entropy injected at the boundary."""
    return Nonce(_base64url_encode(_entropy_bytes(entropy=entropy)))


def rs256_verify(*, jwk_n: JwkModulus, jwk_e: JwkExponent, token: IdToken) -> bool:
    """Verify an RS256 JWT signature with the stdlib (RSA PKCS#1 v1.5 + SHA-256)."""
    parts = token.split(".")
    if len(parts) != JWT_SEGMENT_COUNT:
        _reject_token(event="oidc.signature.rejected", detail="malformed token: not three segments")
    encoded_header, encoded_payload, encoded_signature = parts
    header = _decode_json_segment(
        segment=encoded_header,
        event="oidc.header.rejected",
        detail="malformed token: non-JSON header",
    )
    if not isinstance(header, dict) or header.get("alg") != JWT_ALGORITHM:
        logger.warning("oidc.signature.unexpected_alg")
        return False
    modulus_bytes = _base64url_decode(jwk_n)
    modulus = int.from_bytes(modulus_bytes, "big")
    exponent = int.from_bytes(_base64url_decode(jwk_e), "big")
    if modulus == 0 or exponent == 0:
        _reject_token(event="oidc.jwk.rejected", detail="malformed JWK: n and e must be non-zero")
    signature_bytes = _base64url_decode(encoded_signature)
    if len(signature_bytes) != len(modulus_bytes):
        logger.warning("oidc.signature.rejected", reason="length")
        return False
    signature = int.from_bytes(signature_bytes, "big")
    if signature <= 0 or signature >= modulus:
        logger.warning("oidc.signature.rejected", reason="range")
        return False
    encoded_message = pow(signature, exponent, modulus).to_bytes(
        (modulus.bit_length() + 7) // 8, "big"
    )
    digest = hashlib.sha256(f"{encoded_header}.{encoded_payload}".encode()).digest()
    padding_length = (
        len(encoded_message)
        - len(SHA256_DIGEST_INFO_PREFIX)
        - len(digest)
        - PKCS1_V1_5_OVERHEAD_BYTES
    )
    if padding_length < PKCS1_V1_5_MINIMUM_PADDING_BYTES:
        logger.warning("oidc.signature.rejected", reason="encoding_length")
        return False
    expected = (
        PKCS1_V1_5_PREFIX
        + PKCS1_V1_5_PADDING_BYTE * padding_length
        + PKCS1_V1_5_SEPARATOR_BYTE
        + SHA256_DIGEST_INFO_PREFIX
        + digest
    )
    valid = encoded_message == expected
    if not valid:
        logger.warning("oidc.signature.rejected")
        return False
    logger.debug("oidc.signature.checked", valid=True)
    return True


def _validated_authorized_party(*, claims: dict[str, object]) -> ClientId | None:
    """Parse the optional azp claim without leaking an untyped value."""
    value = claims.get("azp")
    if value is None:
        return None
    if not isinstance(value, str):
        _reject_token(event="oidc.claims.rejected", detail="azp must be a string")
    return ClientId(value)


def _validate_audience(
    *, claims: dict[str, object], client_id: ClientId
) -> tuple[tuple[ClientId, ...], ClientId | None]:
    """Validate aud and azp, returning only branded audience values."""
    audience = claims.get("aud")
    audiences: tuple[ClientId, ...]
    if isinstance(audience, str):
        audiences = (ClientId(audience),)
    elif isinstance(audience, list):
        values: list[ClientId] = []
        for item in audience:
            if not isinstance(item, str):
                _reject_token(
                    event="oidc.claims.rejected",
                    detail="aud array must contain only strings",
                )
            values.append(ClientId(item))
        audiences = tuple(values)
    else:
        _reject_token(event="oidc.claims.rejected", detail="aud missing or not a string/array")
    authorized_party = _validated_authorized_party(claims=claims)
    if client_id not in audiences:
        _reject_token(event="oidc.claims.rejected", detail=f"aud mismatch: {audience!r}")
    if authorized_party is not None and authorized_party != client_id:
        _reject_token(event="oidc.claims.rejected", detail="azp mismatch")
    if len(audiences) > 1 and authorized_party is None:
        _reject_token(
            event="oidc.claims.rejected",
            detail="multi-audience token without azp == client_id",
        )
    return audiences, authorized_party


def _validate_temporal_claims(
    *, claims: dict[str, object], now: datetime
) -> tuple[NumericDate, NumericDate]:
    """Require integer exp/iat NumericDate values and enforce their time bounds."""
    expiration = claims.get("exp")
    if type(expiration) is not int:
        _reject_token(event="oidc.claims.rejected", detail="exp missing or not an integer")
    if expiration <= int(now.timestamp()):
        _reject_token(event="oidc.claims.rejected", detail="token expired")
    issued_at = claims.get("iat")
    if type(issued_at) is not int:
        _reject_token(event="oidc.claims.rejected", detail="iat missing or not an integer")
    if issued_at > int(now.timestamp()) + IAT_CLOCK_SKEW_SECONDS:
        _reject_token(event="oidc.claims.rejected", detail="iat in the future")
    return NumericDate(expiration), NumericDate(issued_at)


def validate_id_token(
    *,
    token: IdToken,
    issuer: IssuerUrl,
    client_id: ClientId,
    nonce: Nonce,
    jwk_n: JwkModulus,
    jwk_e: JwkExponent,
    now: datetime,
) -> IdTokenClaims:
    """Validate the token and parse every consumed claim into its domain type."""
    if not rs256_verify(jwk_n=jwk_n, jwk_e=jwk_e, token=token):
        _reject_token(event="oidc.token.rejected", detail="signature verification failed")
    parts = token.split(".")
    payload = _decode_json_segment(
        segment=parts[1],
        event="oidc.payload.rejected",
        detail="malformed token: non-JSON payload",
    )
    if not isinstance(payload, dict):
        _reject_token(
            event="oidc.payload.rejected", detail="malformed token: payload is not a JSON object"
        )
    # Justification: the payload is untrusted external JSON, now validated as an
    # object; every claim access below is type-checked before use.
    claims = cast("dict[str, object]", payload)
    if claims.get("iss") != issuer:
        _reject_token(event="oidc.claims.rejected", detail=f"iss mismatch: {claims.get('iss')!r}")
    audiences, authorized_party = _validate_audience(claims=claims, client_id=client_id)
    expiration, issued_at = _validate_temporal_claims(claims=claims, now=now)
    if claims.get("nonce") != nonce:
        _reject_token(event="oidc.claims.rejected", detail="nonce mismatch")
    subject = claims.get("sub")
    if subject is not None and not isinstance(subject, str):
        _reject_token(event="oidc.claims.rejected", detail="sub must be a string")
    logger.debug("oidc.claims.validated")
    return IdTokenClaims(
        issuer=issuer,
        audiences=audiences,
        authorized_party=authorized_party,
        subject=Subject(subject) if isinstance(subject, str) else None,
        expires_at=expiration,
        issued_at=issued_at,
        nonce=nonce,
    )


def _endpoint_with_query(*, endpoint: EndpointUrl, parameters: dict[str, str]) -> str:
    """Append parameters without corrupting an existing query or fragment."""
    parts = urlsplit(endpoint)
    query = "&".join(value for value in (parts.query, urlencode(parameters)) if value)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


def build_authorize_url(
    *,
    authorization_endpoint: EndpointUrl,
    client_id: ClientId,
    redirect_uri: RedirectUri,
    state: State,
    nonce: Nonce,
    code_challenge: CodeChallenge,
) -> AuthorizationUrl:
    """Build the authorization request URL (Auth Code + PKCE)."""
    parameters = {
        "response_type": RESPONSE_TYPE_CODE,
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": REQUESTED_SCOPE,
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge,
        "code_challenge_method": CODE_CHALLENGE_METHOD,
    }
    logger.debug("oidc.authorize_url.built")
    return AuthorizationUrl(
        _endpoint_with_query(endpoint=authorization_endpoint, parameters=parameters)
    )


def build_end_session_url(
    *,
    end_session_endpoint: EndpointUrl,
    id_token_hint: IdToken | None,
    post_logout_redirect_uri: RedirectUri,
) -> EndSessionUrl:
    """Build the RP-initiated logout URL; the hint is omitted when absent."""
    query: dict[str, str] = {"post_logout_redirect_uri": str(post_logout_redirect_uri)}
    if id_token_hint is not None:
        query["id_token_hint"] = str(id_token_hint)
    logger.debug("oidc.end_session_url.built", hint_present=id_token_hint is not None)
    return EndSessionUrl(_endpoint_with_query(endpoint=end_session_endpoint, parameters=query))

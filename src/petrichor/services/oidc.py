"""OIDC core logic (RB-19): PKCE, stdlib RS256 validation, claim checks. Pure."""

import base64
import binascii
import hashlib
import json
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable

if TYPE_CHECKING:
    from datetime import datetime
from urllib.parse import urlencode

from petrichor.models.auth import (
    AccessToken,
    ClientId,
    CodeVerifier,
    IdToken,
    InvalidTokenError,
    IssuerUrl,
    Nonce,
    RedirectUri,
    State,
)

PKCE_VERIFIER_BYTES = 32
"""32 random bytes -> 43-char base64url verifier (RFC 7636)."""

JWT_SEGMENT_COUNT = 3
"""A compact JWS has exactly three segments."""

SHA256_DIGEST_INFO_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
"""DER DigestInfo prefix for SHA-256 (RFC 8017 PKCS#1 v1.5)."""

IAT_CLOCK_SKEW_SECONDS = 60
"""Tolerance for iat slightly in the future (NTP skew)."""


def _b64url_decode(data: str) -> bytes:
    """Decode base64url, raising the typed error on malformed input."""
    try:
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (ValueError, binascii.Error) as error:
        raise InvalidTokenError(f"malformed base64url segment: {error}") from error


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def generate_code_verifier(*, entropy: Callable[[], bytes]) -> CodeVerifier:
    """Generate a PKCE code verifier; the entropy source is injected at the boundary."""
    return CodeVerifier(_b64url_encode(entropy()))


def code_challenge_s256(*, code_verifier: CodeVerifier) -> str:
    """Derive the S256 code challenge from the verifier (RFC 7636)."""
    return _b64url_encode(hashlib.sha256(code_verifier.encode()).digest())


def generate_state(*, entropy: Callable[[], bytes]) -> State:
    """Generate the anti-CSRF state parameter; entropy injected at the boundary."""
    return State(_b64url_encode(entropy()))


def generate_nonce(*, entropy: Callable[[], bytes]) -> Nonce:
    """Generate the OIDC nonce; entropy injected at the boundary."""
    return Nonce(_b64url_encode(entropy()))


def rs256_verify(*, jwk_n: str, jwk_e: str, token: IdToken) -> bool:
    """Verify an RS256 JWT signature with the stdlib (RSA PKCS#1 v1.5 + SHA-256)."""
    parts = token.split(".")
    if len(parts) != JWT_SEGMENT_COUNT:
        raise InvalidTokenError("malformed token: not three segments")
    header_b64, payload_b64, signature_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64))
    except (ValueError, json.JSONDecodeError) as error:
        raise InvalidTokenError("malformed token: non-JSON header") from error
    # _b64url_decode raises InvalidTokenError on bad padding, so the remaining
    # decodes (jwk_n, jwk_e, signature, payload) are already typed.
    if not isinstance(header, dict) or header.get("alg") != "RS256":
        return False
    n = int.from_bytes(_b64url_decode(jwk_n), "big")
    e = int.from_bytes(_b64url_decode(jwk_e), "big")
    signature = int.from_bytes(_b64url_decode(signature_b64), "big")
    em = pow(signature, e, n).to_bytes((n.bit_length() + 7) // 8, "big")
    digest_info_prefix = SHA256_DIGEST_INFO_PREFIX
    digest = hashlib.sha256(f"{header_b64}.{payload_b64}".encode()).digest()
    expected = (
        b"\x00\x01"
        + b"\xff" * (len(em) - len(digest_info_prefix) - len(digest) - 3)
        + b"\x00"
        + digest_info_prefix
        + digest
    )
    return em == expected


def validate_id_token(
    *,
    token: IdToken,
    issuer: IssuerUrl,
    client_id: ClientId,
    nonce: Nonce,
    jwk_n: str,
    jwk_e: str,
    now: datetime,
) -> dict[str, object]:
    """Validate signature and claims (iss, aud, exp, iat, nonce); return the claims."""
    if not rs256_verify(jwk_n=jwk_n, jwk_e=jwk_e, token=token):
        raise InvalidTokenError("signature verification failed")
    parts = token.split(".")
    # Justification: the payload is untrusted external JSON; the cast is safe because
    # every claim access below is type-checked (isinstance / membership) before use.
    claims = cast("dict[str, object]", json.loads(_b64url_decode(parts[1])))
    if claims.get("iss") != issuer:
        raise InvalidTokenError(f"iss mismatch: {claims.get('iss')!r}")
    aud = claims.get("aud")
    audiences = aud if isinstance(aud, list) else [aud]
    if client_id not in audiences:
        raise InvalidTokenError(f"aud mismatch: {aud!r}")
    if isinstance(aud, list) and len(aud) > 1 and claims.get("azp") != client_id:
        raise InvalidTokenError("multi-audience token without azp == client_id")
    exp = claims.get("exp", 0)
    if not isinstance(exp, int) or exp <= int(now.timestamp()):
        raise InvalidTokenError("token expired")
    iat = claims.get("iat", 0)
    if not isinstance(iat, int) or iat > int(now.timestamp()) + IAT_CLOCK_SKEW_SECONDS:
        raise InvalidTokenError("iat in the future")
    if claims.get("nonce") != nonce:
        raise InvalidTokenError("nonce mismatch")
    return claims


def build_authorize_url(
    *,
    authorization_endpoint: str,
    client_id: ClientId,
    redirect_uri: RedirectUri,
    state: State,
    nonce: Nonce,
    code_challenge: str,
) -> str:
    """Build the authorization request URL (Auth Code + PKCE)."""
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid profile email",
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{authorization_endpoint}?{query}"


def build_end_session_url(
    *,
    end_session_endpoint: str,
    id_token_hint: IdToken | str,
    post_logout_redirect_uri: str,
) -> str:
    """Build the RP-initiated logout URL."""
    query = urlencode(
        {"id_token_hint": id_token_hint, "post_logout_redirect_uri": post_logout_redirect_uri}
    )
    return f"{end_session_endpoint}?{query}"


def validate_access_token(
    *,
    token: AccessToken,
    issuer: IssuerUrl,
    client_id: ClientId,
    jwk_n: str,
    jwk_e: str,
    now: datetime,
) -> dict[str, object]:
    """Validate an access token (RS256 signature, iss/aud/exp/iat/azp; no nonce)."""
    if not rs256_verify(jwk_n=jwk_n, jwk_e=jwk_e, token=IdToken(token)):
        raise InvalidTokenError("signature verification failed")
    parts = token.split(".")
    if len(parts) != JWT_SEGMENT_COUNT:
        raise InvalidTokenError("malformed token: not three segments")
    # Justification: untrusted external JSON; every claim access is type-checked below.
    try:
        claims = cast("dict[str, object]", json.loads(_b64url_decode(parts[1])))
    except (ValueError, json.JSONDecodeError) as error:
        raise InvalidTokenError("malformed token: non-JSON payload") from error
    if not isinstance(claims, dict):
        raise InvalidTokenError("malformed token: payload is not an object")
    if claims.get("iss") != issuer:
        raise InvalidTokenError(f"iss mismatch: {claims.get('iss')!r}")
    aud = claims.get("aud")
    audiences = aud if isinstance(aud, list) else [aud]
    if client_id not in audiences:
        raise InvalidTokenError(f"aud mismatch: {aud!r}")
    if isinstance(aud, list) and len(aud) > 1 and claims.get("azp") != client_id:
        raise InvalidTokenError("multi-audience token without azp == client_id")
    exp = claims.get("exp", 0)
    if not isinstance(exp, int) or exp <= int(now.timestamp()):
        raise InvalidTokenError("token expired")
    iat = claims.get("iat", 0)
    if not isinstance(iat, int) or iat > int(now.timestamp()) + IAT_CLOCK_SKEW_SECONDS:
        raise InvalidTokenError("iat in the future")
    return claims


def rs256_key_from_jwks(*, jwks: dict[str, object]) -> tuple[str, str]:
    """Extract the RS256 verification key (n, e) from a JWKS document, typed."""
    raw_keys = jwks.get("keys")
    if not isinstance(raw_keys, list):
        raise InvalidTokenError("JWKS carries no keys list")
    # Justification: untrusted external JSON; n/e are validated as non-empty strings.
    keys = cast("list[dict[str, object]]", raw_keys)
    key = next((k for k in keys if k.get("alg") == "RS256"), None)
    jwk_n = key.get("n") if key else None
    jwk_e = key.get("e") if key else None
    if not isinstance(jwk_n, str) or not isinstance(jwk_e, str) or not jwk_n or not jwk_e:
        raise InvalidTokenError("JWKS carries no usable RS256 key")
    return jwk_n, jwk_e

"""OIDC core logic (RB-19): PKCE, stdlib RS256 validation, claim checks. Pure."""

import base64
import hashlib
import json
import secrets
from datetime import UTC, datetime
from typing import cast
from urllib.parse import urlencode

from petrichor.models.auth import ClientId, InvalidTokenError, IssuerUrl

PKCE_VERIFIER_BYTES = 32
"""32 random bytes -> 43-char base64url verifier (RFC 7636)."""


def _b64url_decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def generate_code_verifier() -> str:
    """Generate a PKCE code verifier (secrets, injected at the route layer)."""
    return _b64url_encode(secrets.token_bytes(PKCE_VERIFIER_BYTES))


def code_challenge_s256(*, code_verifier: str) -> str:
    """Derive the S256 code challenge from the verifier (RFC 7636)."""
    return _b64url_encode(hashlib.sha256(code_verifier.encode()).digest())


def generate_state() -> str:
    """Generate the anti-CSRF state parameter."""
    return _b64url_encode(secrets.token_bytes(PKCE_VERIFIER_BYTES))


def rs256_verify(*, jwk_n: str, jwk_e: str, token: str) -> bool:
    """Verify an RS256 JWT signature with the stdlib (RSA PKCS#1 v1.5 + SHA-256)."""
    header_b64, payload_b64, signature_b64 = token.split(".")
    header = json.loads(_b64url_decode(header_b64))
    if header.get("alg") != "RS256":
        return False
    n = int.from_bytes(_b64url_decode(jwk_n), "big")
    e = int.from_bytes(_b64url_decode(jwk_e), "big")
    signature = int.from_bytes(_b64url_decode(signature_b64), "big")
    em = pow(signature, e, n).to_bytes((n.bit_length() + 7) // 8, "big")
    digest_info_prefix = bytes.fromhex("3031300d060960864801650304020105000420")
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
    token: str,
    issuer: IssuerUrl,
    client_id: ClientId,
    nonce: str,
    jwk_n: str,
    jwk_e: str,
    now: datetime,
) -> dict[str, object]:
    """Validate signature and claims (iss, aud, exp, iat, nonce); return the claims."""
    if not rs256_verify(jwk_n=jwk_n, jwk_e=jwk_e, token=token):
        raise InvalidTokenError("signature verification failed")
    parts = token.split(".")
    claims = cast("dict[str, object]", json.loads(_b64url_decode(parts[1])))
    if claims.get("iss") != issuer:
        raise InvalidTokenError(f"iss mismatch: {claims.get('iss')!r}")
    aud = claims.get("aud")
    audiences = aud if isinstance(aud, list) else [aud]
    if client_id not in audiences:
        raise InvalidTokenError(f"aud mismatch: {aud!r}")
    exp = claims.get("exp", 0)
    if not isinstance(exp, int) or exp <= int(now.timestamp()):
        raise InvalidTokenError("token expired")
    iat = claims.get("iat", 0)
    if not isinstance(iat, int) or iat > int(now.timestamp()) + 60:
        raise InvalidTokenError("iat in the future")
    if claims.get("nonce") != nonce:
        raise InvalidTokenError("nonce mismatch")
    return claims


def build_authorize_url(
    *,
    authorization_endpoint: str,
    client_id: ClientId,
    redirect_uri: str,
    state: str,
    nonce: str,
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
    id_token_hint: str,
    post_logout_redirect_uri: str,
) -> str:
    """Build the RP-initiated logout URL."""
    query = urlencode(
        {"id_token_hint": id_token_hint, "post_logout_redirect_uri": post_logout_redirect_uri}
    )
    return f"{end_session_endpoint}?{query}"


def utc_now() -> datetime:
    """Current UTC time (injected at call sites for determinism)."""
    return datetime.now(UTC)

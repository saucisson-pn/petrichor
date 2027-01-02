"""OIDC core logic (RB-19): PKCE and stdlib RS256 validation. Pure."""

import base64
import binascii
import hashlib
import json
from collections.abc import Callable  # noqa: TC003 - public annotations resolve at runtime
from typing import NoReturn

import structlog

from petrichor.models.auth import (
    JWT_ALGORITHM,
    CodeChallenge,
    CodeVerifier,
    IdToken,
    InvalidPendingLoginError,
    InvalidTokenError,
    JwkExponent,
    JwkModulus,
    Nonce,
    State,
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

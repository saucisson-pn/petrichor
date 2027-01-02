"""OIDC core logic (RB-19): PKCE helpers. Pure."""

import base64
import hashlib
from collections.abc import Callable  # noqa: TC003 - public annotations resolve at runtime

from petrichor.models.auth import (
    CodeChallenge,
    CodeVerifier,
    InvalidPendingLoginError,
    Nonce,
    State,
)

PKCE_VERIFIER_BYTES = 32
"""32 random bytes -> 43-char base64url verifier (RFC 7636)."""


def _base64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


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

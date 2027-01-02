"""OIDC PKCE helper tests (RB-19)."""

import base64
import secrets
from functools import partial

import pytest

from petrichor.models.auth import CodeVerifier, InvalidPendingLoginError
from petrichor.services import oidc


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _fixed_entropy(*, value: bytes) -> bytes:
    return value


def test_generate_helpers_use_all_injected_entropy() -> None:
    """Each generator returns the exact encoding and changes with its own entropy."""
    for generator in (oidc.generate_code_verifier, oidc.generate_state, oidc.generate_nonce):
        fixed = partial(_fixed_entropy, value=b"\x01" * oidc.PKCE_VERIFIER_BYTES)
        other = partial(_fixed_entropy, value=b"\x02" * oidc.PKCE_VERIFIER_BYTES)
        expected = _base64url(b"\x01" * oidc.PKCE_VERIFIER_BYTES)
        assert generator(entropy=fixed) == expected
        assert generator(entropy=other) != expected


def test_oidc_entropy_helpers_reject_wrong_lengths() -> None:
    """PKCE, state, and nonce reject empty, short, and long entropy sources."""
    for generator in (oidc.generate_code_verifier, oidc.generate_state, oidc.generate_nonce):
        for entropy in (
            b"",
            b"x",
            b"x" * (oidc.PKCE_VERIFIER_BYTES - 1),
            b"x" * (oidc.PKCE_VERIFIER_BYTES + 1),
        ):
            with pytest.raises(
                InvalidPendingLoginError,
                match=f"exactly {oidc.PKCE_VERIFIER_BYTES} bytes",
            ):
                generator(entropy=partial(_fixed_entropy, value=entropy))


def test_pkce_challenge_roundtrip_property() -> None:
    """Property: for any verifier, the S256 challenge is 43-char base64url and stable."""
    for _ in range(20):
        verifier = CodeVerifier(_base64url(secrets.token_bytes(32)))
        challenge = oidc.code_challenge_s256(code_verifier=verifier)
        assert len(challenge) == 43
        assert challenge == oidc.code_challenge_s256(code_verifier=verifier)


def test_pkce_s256_rfc7636_vector() -> None:
    """RFC 7636 appendix B known vector."""
    verifier = CodeVerifier("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")
    assert (
        oidc.code_challenge_s256(code_verifier=verifier)
        == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    )

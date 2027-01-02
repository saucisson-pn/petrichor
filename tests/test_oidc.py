"""OIDC PKCE and RS256 tests (RB-19)."""

import base64
import json
import secrets
from functools import partial

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from structlog.testing import capture_logs

from petrichor.models.auth import (
    CodeVerifier,
    IdToken,
    InvalidPendingLoginError,
    InvalidTokenError,
    JwkExponent,
    JwkModulus,
)
from petrichor.services import oidc

SIGNATURE_SAMPLE_STRIDE = 17
SIGNATURE_REPLACEMENT_COUNT = 8


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _fixed_entropy(*, value: bytes) -> bytes:
    return value


@pytest.fixture(scope="module")
def rsa_keypair() -> tuple[rsa.RSAPrivateKey, JwkModulus, JwkExponent]:
    """A dev-only RSA keypair; returns the key and its JWK n/e."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = key.public_key().public_numbers()
    return (
        key,
        JwkModulus(_base64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big"))),
        JwkExponent(_base64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big"))),
    )


def _sign(*, key: rsa.RSAPrivateKey, header: dict[str, object], payload: dict[str, object]) -> str:
    encoded_header = _base64url(json.dumps(header).encode())
    encoded_payload = _base64url(json.dumps(payload).encode())
    signature = key.sign(
        f"{encoded_header}.{encoded_payload}".encode(), padding.PKCS1v15(), hashes.SHA256()
    )
    return f"{encoded_header}.{encoded_payload}.{_base64url(signature)}"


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


def test_rs256_rejects_sampled_single_character_tampers(
    rsa_keypair: tuple[rsa.RSAPrivateKey, JwkModulus, JwkExponent],
) -> None:
    """Property: sampled single-character signature changes invalidate verification."""
    key, n, e = rsa_keypair
    token = IdToken(_sign(key=key, header={"alg": "RS256", "typ": "JWT"}, payload={"sub": "alice"}))
    signature_base64 = token.split(".")[2]
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    for index in range(0, len(signature_base64), SIGNATURE_SAMPLE_STRIDE):
        for replacement in alphabet[:SIGNATURE_REPLACEMENT_COUNT]:
            if replacement == signature_base64[index]:
                continue
            tampered = IdToken(
                signature_base64[:index] + replacement + signature_base64[index + 1 :]
            )
            tampered_token = IdToken(f"{token.split('.')[0]}.{token.split('.')[1]}.{tampered}")
            assert not oidc.rs256_verify(jwk_n=n, jwk_e=e, token=tampered_token)


def test_rs256_verify_rejects_non_alphabet_signature_characters(
    rsa_keypair: tuple[rsa.RSAPrivateKey, JwkModulus, JwkExponent],
) -> None:
    """Junk inserted into a valid signature is rejected, never decoded away."""
    key, n, e = rsa_keypair
    token = _id_token(key=key, claims={"sub": "alice"})
    encoded_header, encoded_payload, encoded_signature = token.split(".")
    tampered = IdToken(
        f"{encoded_header}.{encoded_payload}.{encoded_signature[:5]}!{encoded_signature[5:]}"
    )
    with capture_logs() as logs, pytest.raises(InvalidTokenError):
        oidc.rs256_verify(jwk_n=n, jwk_e=e, token=tampered)
    assert any(
        entry["event"] == "oidc.base64url.rejected" and entry["log_level"] == "warning"
        for entry in logs
    )


def test_rs256_verify_rejects_non_canonical_signature_length(
    rsa_keypair: tuple[rsa.RSAPrivateKey, JwkModulus, JwkExponent],
) -> None:
    """A leading zero octet cannot change the JWS signature's required length."""
    key, n, e = rsa_keypair
    token = _id_token(key=key, claims={"sub": "alice"})
    encoded_header, encoded_payload, encoded_signature = token.split(".")
    signature = base64.urlsafe_b64decode(encoded_signature + "=" * (-len(encoded_signature) % 4))
    extended_signature = _base64url(b"\x00" + signature)
    tampered = IdToken(f"{encoded_header}.{encoded_payload}.{extended_signature}")
    with capture_logs() as logs:
        assert not oidc.rs256_verify(jwk_n=n, jwk_e=e, token=tampered)
    assert any(
        entry["event"] == "oidc.signature.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "length"
        for entry in logs
    )


def test_rs256_verify_rejects_a_block_too_short_for_canonical_padding() -> None:
    """A short RSA block cannot bypass the RFC 8017 minimum padding rule."""
    encoded_header = _base64url(b'{"alg":"RS256"}')
    encoded_payload = _base64url(b"{}")
    signature = _base64url(b"\x01" * 32)
    token = IdToken(f"{encoded_header}.{encoded_payload}.{signature}")
    modulus = JwkModulus(_base64url(b"\x02" + b"\x01" * 31))
    with capture_logs() as logs:
        assert not oidc.rs256_verify(
            jwk_n=modulus,
            jwk_e=JwkExponent("AQAB"),
            token=token,
        )
    assert any(
        entry["event"] == "oidc.signature.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "encoding_length"
        for entry in logs
    )


def test_rs256_verify_rejects_a_malleated_signature_plus_modulus() -> None:
    """s+n has the same length and RSA result, so only the range check rejects it."""
    modulus_limit = (1 << 2048) - (1 << 2044)
    for _ in range(32):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        numbers = key.public_key().public_numbers()
        if numbers.n < modulus_limit:
            break
    else:
        pytest.fail("could not generate a modulus with room for the malleated signature")
    modulus_bytes = numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")
    modulus = JwkModulus(_base64url(modulus_bytes))
    exponent = JwkExponent(_base64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")))
    for counter in range(256):
        token = _id_token(key=key, claims={"sub": f"alice-{counter}"})
        encoded_header, encoded_payload, encoded_signature = token.split(".")
        signature_bytes = base64.urlsafe_b64decode(
            encoded_signature + "=" * (-len(encoded_signature) % 4)
        )
        signature = int.from_bytes(signature_bytes, "big")
        if signature + numbers.n < 1 << (8 * len(signature_bytes)):
            break
    else:
        pytest.fail("could not sign a payload with room for the malleated signature")
    malleated = (signature + numbers.n).to_bytes(len(signature_bytes), "big")
    tampered = IdToken(f"{encoded_header}.{encoded_payload}.{_base64url(malleated)}")
    assert oidc.rs256_verify(jwk_n=modulus, jwk_e=exponent, token=token)
    with capture_logs() as logs:
        assert not oidc.rs256_verify(jwk_n=modulus, jwk_e=exponent, token=tampered)
    assert any(
        entry["event"] == "oidc.signature.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "range"
        for entry in logs
    )


def test_rs256_verify_rejects_empty_jwk_parameters(
    rsa_keypair: tuple[rsa.RSAPrivateKey, JwkModulus, JwkExponent],
) -> None:
    """Empty JWK n/e values raise the typed error before modular exponentiation."""
    key, n, e = rsa_keypair
    token = IdToken(_sign(key=key, header={"alg": "RS256", "typ": "JWT"}, payload={"sub": "alice"}))
    for modulus, exponent in ((JwkModulus(""), e), (n, JwkExponent(""))):
        with capture_logs() as logs, pytest.raises(InvalidTokenError):
            oidc.rs256_verify(jwk_n=modulus, jwk_e=exponent, token=token)
        assert any(
            entry["event"] == "oidc.jwk.rejected" and entry["log_level"] == "warning"
            for entry in logs
        )


def test_rs256_verify_rejects_non_json_header_constants(
    rsa_keypair: tuple[rsa.RSAPrivateKey, JwkModulus, JwkExponent],
) -> None:
    """NaN in a signed header is not accepted as JSON by the strict decoder."""
    key, n, e = rsa_keypair
    encoded_header = _base64url(b'{"alg":"RS256","extra":NaN}')
    encoded_payload = _base64url(b"{}")
    signature = key.sign(
        f"{encoded_header}.{encoded_payload}".encode(), padding.PKCS1v15(), hashes.SHA256()
    )
    token = IdToken(f"{encoded_header}.{encoded_payload}.{_base64url(signature)}")
    with pytest.raises(InvalidTokenError):
        oidc.rs256_verify(jwk_n=n, jwk_e=e, token=token)


def test_pkce_s256_rfc7636_vector() -> None:
    """RFC 7636 appendix B known vector."""
    verifier = CodeVerifier("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")
    assert (
        oidc.code_challenge_s256(code_verifier=verifier)
        == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    )


def test_rs256_verify_accepts_valid_and_rejects_tampered(
    rsa_keypair: tuple[rsa.RSAPrivateKey, JwkModulus, JwkExponent],
) -> None:
    """Stdlib RS256 verification accepts a valid signature, rejects tampering."""
    key, n, e = rsa_keypair
    token = IdToken(_sign(key=key, header={"alg": "RS256", "typ": "JWT"}, payload={"sub": "alice"}))
    assert oidc.rs256_verify(jwk_n=n, jwk_e=e, token=token)
    tampered = IdToken(token[:-2] + ("AA" if not token.endswith("AA") else "BB"))
    assert not oidc.rs256_verify(jwk_n=n, jwk_e=e, token=tampered)


def _id_token(*, key: rsa.RSAPrivateKey, claims: dict[str, object]) -> IdToken:
    return IdToken(_sign(key=key, header={"alg": "RS256", "typ": "JWT"}, payload=claims))

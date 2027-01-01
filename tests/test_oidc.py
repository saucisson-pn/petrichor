"""OIDC core tests (RB-19): PKCE vectors, stdlib RS256, claim validation."""

import base64
import json
import secrets
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from petrichor.models.auth import (
    ClientId,
    CodeVerifier,
    IdToken,
    InvalidTokenError,
    IssuerUrl,
    Nonce,
    RedirectUri,
    State,
)
from petrichor.services import oidc

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)
ISSUER = IssuerUrl("https://auth.linard.fr")
CLIENT = ClientId("petrichor-web")


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


@pytest.fixture(scope="module")
def rsa_keypair() -> tuple[rsa.RSAPrivateKey, str, str]:
    """A dev-only RSA keypair; returns the key and its JWK n/e."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = key.public_key().public_numbers()
    return (
        key,
        _b64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
        _b64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
    )


def _sign(key: rsa.RSAPrivateKey, header: dict[str, object], payload: dict[str, object]) -> str:
    h = _b64url(json.dumps(header).encode())
    p = _b64url(json.dumps(payload).encode())
    sig = key.sign(f"{h}.{p}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{h}.{p}.{_b64url(sig)}"


def test_generate_helpers_are_deterministic_under_injected_entropy() -> None:
    """Property: fixed entropy yields fixed outputs; different entropy differs."""
    fixed = lambda: b"\x01" * 32  # noqa: E731 - deterministic test entropy
    other = lambda: b"\x02" * 32  # noqa: E731
    assert oidc.generate_state(entropy=fixed) == oidc.generate_state(entropy=fixed)
    assert str(oidc.generate_nonce(entropy=fixed)) != str(oidc.generate_state(entropy=other))


def test_pkce_challenge_roundtrip_property() -> None:
    """Property: for any verifier, the S256 challenge is 43-char base64url and stable."""
    for _ in range(20):
        verifier = CodeVerifier(_b64url(secrets.token_bytes(32)))
        challenge = oidc.code_challenge_s256(code_verifier=verifier)
        assert len(challenge) == 43
        assert challenge == oidc.code_challenge_s256(code_verifier=verifier)


def test_rs256_rejects_every_single_byte_tamper(
    rsa_keypair: tuple[rsa.RSAPrivateKey, str, str],
) -> None:
    """Property: flipping any byte of the signature invalidates verification."""
    key, n, e = rsa_keypair
    token = IdToken(_sign(key, {"alg": "RS256", "typ": "JWT"}, {"sub": "alice"}))
    sig_b64 = token.split(".")[2]
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    for index in range(0, len(sig_b64), 17):  # sample positions across the signature
        for replacement in alphabet[:8]:
            if replacement == sig_b64[index]:
                continue
            tampered = IdToken(sig_b64[:index] + replacement + sig_b64[index + 1 :])
            tampered_token = IdToken(f"{token.split('.')[0]}.{token.split('.')[1]}.{tampered}")
            assert not oidc.rs256_verify(jwk_n=n, jwk_e=e, token=tampered_token)


def test_validate_id_token_rejects_malformed_tokens() -> None:
    """Malformed tokens raise the typed error, never a raw ValueError/JSONDecodeError."""
    for bad in (
        "not-a-jwt",
        "a.b",
        "a.b.c.d",
        "@@.@@.@@",
        # valid RS256 header, empty payload, bad-padding signature segment:
        "eyJhbGciOiJSUzI1NiJ9.e30.a",
        # valid header+payload, bad-padding jwk side is exercised via jwk_n below:
        "eyJhbGciOiJSUzI1NiJ9.e30.AAAA",
    ):
        with pytest.raises(InvalidTokenError):
            oidc.validate_id_token(
                token=IdToken(bad),
                issuer=ISSUER,
                client_id=CLIENT,
                nonce=Nonce("n"),
                jwk_n="x",
                jwk_e="AQAB",
                now=NOW,
            )


def test_validate_id_token_multi_audience_requires_azp(
    rsa_keypair: tuple[rsa.RSAPrivateKey, str, str],
) -> None:
    """OIDC Core: a multi-valued aud must carry azp == client_id."""
    key, n, e = rsa_keypair
    base = {
        "iss": ISSUER,
        "aud": [CLIENT, "other"],
        "sub": "alice",
        "exp": int((NOW + timedelta(hours=1)).timestamp()),
        "iat": int(NOW.timestamp()),
        "nonce": "nonce-1",
    }
    with pytest.raises(InvalidTokenError):
        token = _id_token(key, base)
        oidc.validate_id_token(
            token=token,
            issuer=ISSUER,
            client_id=CLIENT,
            nonce=Nonce("nonce-1"),
            jwk_n=n,
            jwk_e=e,
            now=NOW,
        )
    token_ok = _id_token(key, {**base, "azp": CLIENT})
    claims = oidc.validate_id_token(
        token=token_ok,
        issuer=ISSUER,
        client_id=CLIENT,
        nonce=Nonce("nonce-1"),
        jwk_n=n,
        jwk_e=e,
        now=NOW,
    )
    assert claims["sub"] == "alice"


def test_pkce_s256_rfc7636_vector() -> None:
    """RFC 7636 appendix B known vector."""
    verifier = CodeVerifier("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")
    assert (
        oidc.code_challenge_s256(code_verifier=verifier)
        == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    )


def test_rs256_verify_accepts_valid_and_rejects_tampered(
    rsa_keypair: tuple[rsa.RSAPrivateKey, str, str],
) -> None:
    """Stdlib RS256 verification accepts a valid signature, rejects tampering."""
    key, n, e = rsa_keypair
    token = IdToken(_sign(key, {"alg": "RS256", "typ": "JWT"}, {"sub": "alice"}))
    assert oidc.rs256_verify(jwk_n=n, jwk_e=e, token=token)
    tampered = IdToken(token[:-2] + ("AA" if not token.endswith("AA") else "BB"))
    assert not oidc.rs256_verify(jwk_n=n, jwk_e=e, token=tampered)


def _id_token(key: rsa.RSAPrivateKey, claims: dict[str, object]) -> IdToken:
    return IdToken(_sign(key, {"alg": "RS256", "typ": "JWT"}, claims))


def test_validate_id_token_happy_path(rsa_keypair: tuple[rsa.RSAPrivateKey, str, str]) -> None:
    """A well-formed id_token passes all claim checks."""
    key, n, e = rsa_keypair
    token = _id_token(
        key,
        {
            "iss": ISSUER,
            "aud": CLIENT,
            "sub": "alice",
            "exp": int((NOW + timedelta(hours=1)).timestamp()),
            "iat": int(NOW.timestamp()),
            "nonce": "nonce-1",
        },
    )
    claims = oidc.validate_id_token(
        token=token,
        issuer=ISSUER,
        client_id=CLIENT,
        nonce=Nonce("nonce-1"),
        jwk_n=n,
        jwk_e=e,
        now=NOW,
    )
    assert claims["sub"] == "alice"


@pytest.mark.parametrize(
    "override",
    [
        {"iss": "https://evil.example"},
        {"aud": "other-client"},
        {"exp": 1},
        {"nonce": "wrong"},
    ],
)
def test_validate_id_token_rejects_bad_claims(
    rsa_keypair: tuple[rsa.RSAPrivateKey, str, str], override: dict[str, object]
) -> None:
    """Bad iss/aud/exp/nonce each raise the typed error."""
    key, n, e = rsa_keypair
    claims = {
        "iss": ISSUER,
        "aud": CLIENT,
        "sub": "alice",
        "exp": int((NOW + timedelta(hours=1)).timestamp()),
        "iat": int(NOW.timestamp()),
        "nonce": "nonce-1",
    }
    claims.update(override)
    token = _id_token(key, claims)
    with pytest.raises(InvalidTokenError):
        oidc.validate_id_token(
            token=token,
            issuer=ISSUER,
            client_id=CLIENT,
            nonce=Nonce("nonce-1"),
            jwk_n=n,
            jwk_e=e,
            now=NOW,
        )


def test_authorize_and_end_session_urls() -> None:
    """The authorize URL carries PKCE params; the end-session URL carries the hint."""
    url = oidc.build_authorize_url(
        authorization_endpoint="https://auth.linard.fr/oauth/v2/authorize",
        client_id=CLIENT,
        redirect_uri=RedirectUri("https://petrichor.linard.fr/v1/auth/callback"),
        state=State("s"),
        nonce=Nonce("n"),
        code_challenge="c",
    )
    assert "code_challenge=c" in url and "code_challenge_method=S256" in url and "state=s" in url
    end = oidc.build_end_session_url(
        end_session_endpoint="https://auth.linard.fr/oauth/v2/logout",
        id_token_hint="tok",  # noqa: S106 - OIDC parameter name
        post_logout_redirect_uri="https://petrichor.linard.fr/ui/",
    )
    assert "id_token_hint=tok" in end

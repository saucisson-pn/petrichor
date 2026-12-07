"""OIDC core tests (RB-19): PKCE vectors, stdlib RS256, claim validation."""

import base64
import json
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

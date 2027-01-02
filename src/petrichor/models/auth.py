"""Authentication domain types (RB-19/M3, ADR-0101): pure, deterministic."""

# The datetime import stays at runtime (noqa TC003 below): the WebSession
# annotations must resolve at runtime (typing.get_type_hints over the
# dataclass), not only under TYPE_CHECKING.
from dataclasses import dataclass, field
from datetime import datetime  # noqa: TC003
from typing import Literal, NewType

IssuerUrl = NewType("IssuerUrl", str)
"""The OIDC issuer URL (https), from AUTH_ISSUER."""

ClientId = NewType("ClientId", str)
"""The OIDC Web client id."""

ClientSecret = NewType("ClientSecret", str)
"""The OIDC Web client secret, never logged."""

RedirectUri = NewType("RedirectUri", str)
"""The registered OAuth2 redirect URI."""

ReturnTo = NewType("ReturnTo", str)
"""The local path returned to after the authorization flow."""

SessionId = NewType("SessionId", str)
"""The opaque applicative session id carried by the cookie."""

Subject = NewType("Subject", str)
"""The authenticated user's subject claim (Zitadel user id)."""

State = NewType("State", str)
"""The anti-CSRF state parameter of one authorization request."""

StateHash = NewType("StateHash", str)
"""The SHA-256 hash persisted instead of the bearer state value."""

BrowserBinding = NewType("BrowserBinding", str)
"""The random login cookie binding one browser to one authorization transaction."""

BrowserBindingHash = NewType("BrowserBindingHash", str)
"""The SHA-256 hash persisted instead of the browser-binding cookie value."""

NumericDate = NewType("NumericDate", int)
"""An OIDC NumericDate: seconds since the Unix epoch, UTC."""

Nonce = NewType("Nonce", str)
"""The OIDC nonce bound to one id_token."""

CodeVerifier = NewType("CodeVerifier", str)
"""The PKCE code verifier (RFC 7636), kept server-side only."""

CodeChallenge = NewType("CodeChallenge", str)
"""The derived S256 PKCE challenge sent to the authorization endpoint."""

AuthorizationUrl = NewType("AuthorizationUrl", str)
"""The complete authorization-request URL returned to the browser."""

EndSessionUrl = NewType("EndSessionUrl", str)
"""The complete RP-initiated logout URL returned to the browser."""

IdToken = NewType("IdToken", str)
"""A signed OIDC id_token (JWT), stored with the session for logout."""

DiscoveryUrl = NewType("DiscoveryUrl", str)
"""The issuer's discovery document URL, built per OIDC Discovery section 4.3."""

CsrfToken = NewType("CsrfToken", str)
"""The session-bound CSRF token (synchronizer token pattern, OWASP)."""

AuthorizationCode = NewType("AuthorizationCode", str)
"""The one-time authorization code from the callback query."""

EndpointUrl = NewType("EndpointUrl", str)
"""An OAuth2/OIDC endpoint URL carried by the discovery document."""

JwkModulus = NewType("JwkModulus", str)
"""The base64url-encoded modulus of an RSA JSON Web Key."""

JwkExponent = NewType("JwkExponent", str)
"""The base64url-encoded exponent of an RSA JSON Web Key."""

SESSION_COOKIE = "petrichor-session"
"""The applicative session cookie name (harmonized with the sibling apps)."""

CSRF_HEADER = "x-csrf-token"
"""The header carrying the session-bound CSRF token on state-changing posts."""

LOGIN_BINDING_COOKIE = "petrichor-login-binding"
"""The HttpOnly cookie binding the initiating browser to its pending login."""

LOGIN_BINDING_COOKIE_PATH = "/v1/auth"
"""The narrow path scope of the pending-login binding cookie."""

SESSION_TTL_SECONDS = 8 * 3600
"""Bounded session lifetime, 8 h (ADR-0101)."""

SESSION_ID_LENGTH = 64
"""Hex-encoded session id length shared by generation and persistence."""

SESSION_ID_BYTES = SESSION_ID_LENGTH // 2
"""Entropy bytes needed to generate one full-length hexadecimal session id."""

SUBJECT_LENGTH = 255
"""Maximum persisted length of the identity-provider subject claim."""

CSRF_TOKEN_LENGTH = 64
"""Maximum persisted length of a session-bound CSRF token."""

CSRF_TOKEN_ENCODED_LENGTH = 43
"""Encoded length of a CSRF token generated from 32 random bytes."""

PENDING_LOGIN_TTL_SECONDS = 600
"""A pending authorization transaction lives 10 minutes."""

STATE_HASH_LENGTH = 64
"""Hex-encoded SHA-256 state hash length persisted by pending-login stores."""

NONCE_LENGTH = 43
"""Encoded length of a nonce generated from 32 random bytes."""

PKCE_VERIFIER_LENGTH = 43
"""Encoded length of a PKCE verifier generated from 32 random bytes."""

BROWSER_BINDING_LENGTH = 43
"""Encoded length of a browser binding generated from 32 random bytes."""

BROWSER_BINDING_HASH_LENGTH = 64
"""Hex-encoded SHA-256 browser-binding hash length."""

JwtAlgorithm = Literal["RS256"]
"""The closed set of JWS algorithms accepted by the authentication domain."""

JWT_ALGORITHM: JwtAlgorithm = "RS256"
"""The only accepted JWS algorithm (stdlib RSA PKCS#1 v1.5 + SHA-256)."""


@dataclass(frozen=True, kw_only=True)
class AuthSettings:
    """The AUTH_* env contract, parsed once at the composition root.

    Every field is a branded domain primitive, so the client secret never
    lives in an untyped mapping and a misspelled access is a type error.
    """

    issuer: IssuerUrl
    client_id: ClientId
    client_secret: ClientSecret = field(repr=False)
    redirect_uri: RedirectUri


@dataclass(frozen=True, kw_only=True)
class WebSession:
    """One applicative session, stored server-side; the cookie carries only the id."""

    session_id: SessionId = field(repr=False)
    subject: Subject
    created_at: datetime
    expires_at: datetime
    id_token: IdToken = field(repr=False)
    csrf_token: CsrfToken = field(repr=False)


@dataclass(frozen=True, kw_only=True)
class IdTokenClaims:
    """Validated ID-token claims parsed into domain primitives."""

    issuer: IssuerUrl
    audiences: tuple[ClientId, ...]
    authorized_party: ClientId | None
    subject: Subject | None
    expires_at: NumericDate
    issued_at: NumericDate
    nonce: Nonce


def _validate_pending_timestamps(*, created_at: datetime, expires_at: datetime) -> None:
    if created_at.tzinfo is None or expires_at.tzinfo is None:
        raise InvalidPendingLoginError("pending login timestamps must be timezone-aware")
    if expires_at <= created_at:
        raise InvalidPendingLoginError("pending login expiry must follow its creation")


@dataclass(frozen=True, kw_only=True)
class PendingLogin:
    """One short-lived authorization transaction, consumed at most once."""

    state: State = field(repr=False)
    browser_binding: BrowserBinding = field(repr=False)
    nonce: Nonce = field(repr=False)
    code_verifier: CodeVerifier = field(repr=False)
    return_to: ReturnTo
    created_at: datetime
    expires_at: datetime

    def __post_init__(self) -> None:
        """Enforce aware timestamps and a positive transaction lifetime."""
        _validate_pending_timestamps(created_at=self.created_at, expires_at=self.expires_at)


@dataclass(frozen=True, kw_only=True)
class StoredPendingLogin:
    """The at-rest transaction shape: bearer state and cookie exist only as hashes."""

    state_hash: StateHash = field(repr=False)
    browser_binding_hash: BrowserBindingHash = field(repr=False)
    nonce: Nonce = field(repr=False)
    code_verifier: CodeVerifier = field(repr=False)
    return_to: ReturnTo
    created_at: datetime
    expires_at: datetime

    def __post_init__(self) -> None:
        """Enforce the same temporal contract as the presented transaction."""
        _validate_pending_timestamps(created_at=self.created_at, expires_at=self.expires_at)


class AuthError(Exception):
    """Typed domain error of the auth services."""


class AuthConfigurationError(AuthError):
    """Authentication is configured without its required durable infrastructure."""


class InvalidTokenError(AuthError):
    """A token failed signature or claim validation."""


class DiscoveryError(AuthError):
    """The issuer discovery document or JWKS could not be fetched/parsed."""


class CodeExchangeError(AuthError):
    """The authorization code exchange failed."""


class DuplicateSessionError(AuthError):
    """A session with the same id already exists (collision or replay)."""


class InvalidSessionError(AuthError):
    """Session material violates its generation or persistence contract."""


class SessionPersistenceError(AuthError):
    """A non-duplicate database constraint rejected a session write."""


class InvalidPendingLoginError(AuthError):
    """A pending authorization transaction violates its domain contract."""


class DuplicatePendingLoginError(AuthError):
    """A pending transaction with the same state hash already exists."""


class PendingLoginPersistenceError(AuthError):
    """A non-duplicate database constraint rejected a pending-login write."""


@dataclass(frozen=True, kw_only=True)
class DiscoveryDocument:
    """The parsed discovery document (parsed at the adapter boundary)."""

    issuer: IssuerUrl
    authorization_endpoint: EndpointUrl
    token_endpoint: EndpointUrl
    jwks_uri: EndpointUrl
    end_session_endpoint: EndpointUrl


@dataclass(frozen=True, kw_only=True)
class JsonWebKey:
    """One JWK, restricted to the fields the RS256 verification consumes."""

    alg: JwtAlgorithm
    n: JwkModulus
    e: JwkExponent


@dataclass(frozen=True, kw_only=True)
class JwkSet:
    """The parsed JWKS (parsed at the adapter boundary)."""

    keys: tuple[JsonWebKey, ...]

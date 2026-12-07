"""Authentication domain types (RB-19/M3, ADR-0101): pure, deterministic."""

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, NewType

if TYPE_CHECKING:
    from datetime import datetime

IssuerUrl = NewType("IssuerUrl", str)
"""The OIDC issuer URL (https), from AUTH_ISSUER."""

ClientId = NewType("ClientId", str)
"""The OIDC Web client id."""

ClientSecret = NewType("ClientSecret", str)
"""The OIDC Web client secret, never logged."""

RedirectUri = NewType("RedirectUri", str)
"""The registered OAuth2 redirect URI."""

SessionId = NewType("SessionId", str)
"""The opaque applicative session id carried by the cookie."""

Subject = NewType("Subject", str)
"""The authenticated user's subject claim (Zitadel user id)."""

State = NewType("State", str)
"""The anti-CSRF state parameter of one authorization request."""

Nonce = NewType("Nonce", str)
"""The OIDC nonce bound to one id_token."""

CodeVerifier = NewType("CodeVerifier", str)
"""The PKCE code verifier (RFC 7636), kept server-side only."""

IdToken = NewType("IdToken", str)

AccessToken = NewType("AccessToken", str)
"""An OIDC access token (JWT), presented as a Bearer credential."""
"""A signed OIDC id_token (JWT), stored with the session for logout."""

SESSION_COOKIE = "petrichor-session"
"""The applicative session cookie name (harmonized with the sibling apps)."""

SESSION_TTL_SECONDS = 8 * 3600
"""Bounded session lifetime, 8 h (ADR-0101)."""


@dataclass(frozen=True)
class WebSession:
    """One applicative session, stored server-side; the cookie carries only the id."""

    session_id: SessionId
    subject: Subject
    created_at: datetime
    expires_at: datetime
    id_token: IdToken


class CredentialKind(Enum):
    """How a request was authenticated (closed set)."""

    SESSION_COOKIE = "session-cookie"
    BEARER_JWT = "bearer-jwt"
    BEARER_PAT = "bearer-pat"
    DEV_BYPASS = "dev-bypass"


@dataclass(frozen=True)
class Principal:
    """The authenticated identity of one request."""

    subject: Subject
    via: CredentialKind


REASON_MISSING_CREDENTIALS = "missing_credentials"
REASON_INVALID_SESSION = "invalid_session"
REASON_UNSUPPORTED_SCHEME = "unsupported_authorization_scheme"
REASON_INVALID_BEARER_TOKEN = "invalid_bearer_token"  # noqa: S105 - reason slug, not a secret
REASON_AUTH_NOT_CONFIGURED = "auth_not_configured"
REASON_DEV_BYPASS_FORBIDDEN = "dev_bypass_forbidden"


class AuthError(Exception):
    """Typed domain error of the auth services."""


class InvalidTokenError(AuthError):
    """A token failed signature or claim validation."""


class DiscoveryError(AuthError):
    """The issuer discovery document or JWKS could not be fetched/parsed."""


class CodeExchangeError(AuthError):
    """The authorization code exchange failed."""


class IntrospectionError(AuthError):
    """The token introspection call failed."""


class UnauthorizedError(AuthError):
    """A request carried no acceptable credential; reason is a REASON_* constant."""

    def __init__(self, *, reason: str, detail: str) -> None:
        """Carry the machine-readable reason and the human detail."""
        super().__init__(detail)
        self.reason = reason

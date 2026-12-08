"""Authentication domain types (RB-19/M3, ADR-0101): pure, deterministic."""

from dataclasses import dataclass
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


class AuthError(Exception):
    """Typed domain error of the auth services."""


class InvalidTokenError(AuthError):
    """A token failed signature or claim validation."""


class DiscoveryError(AuthError):
    """The issuer discovery document or JWKS could not be fetched/parsed."""


class CodeExchangeError(AuthError):
    """The authorization code exchange failed."""

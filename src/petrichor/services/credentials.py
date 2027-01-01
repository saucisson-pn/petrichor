"""Credentials middleware (RB-20): session cookie, Bearer JWT, Bearer PAT via introspection.

Every protected /v1/ endpoint authenticates through CredentialsService before
routing. The AUTH_DISABLED=1 local-dev bypass is permanent but the composition
root refuses to combine it with PETRICHOR_ENV=production. No static credential
exists (no X-API-Key successor). Rejections are uniform 401 problem+json with
a structured reason, narrated by DEBUG events.
"""

from typing import TYPE_CHECKING

import structlog

from petrichor.models.auth import (
    REASON_AUTH_NOT_CONFIGURED,
    REASON_INVALID_BEARER_TOKEN,
    REASON_INVALID_SESSION,
    REASON_MISSING_CREDENTIALS,
    REASON_UNSUPPORTED_SCHEME,
    AccessToken,
    AuthError,
    ClientId,
    ClientSecret,
    CredentialKind,
    IntrospectionError,
    InvalidTokenError,
    IssuerUrl,
    Principal,
    SessionId,
    Subject,
    UnauthorizedError,
)
from petrichor.services import oidc

if TYPE_CHECKING:
    from datetime import datetime

    from petrichor.services.ports import OidcProvider, SessionStore

logger = structlog.get_logger(__name__)

BEARER_SCHEME = "bearer"
DEV_BYPASS_SUBJECT = Subject("local-dev-bypass")
"""The synthetic identity of the AUTH_DISABLED=1 local-dev bypass."""


class CredentialsService:
    """Authenticates one request from its cookie and Authorization header."""

    def __init__(
        self,
        *,
        sessions: SessionStore,
        oidc_provider: OidcProvider | None,
        issuer: IssuerUrl | None,
        audience: ClientId | None,
        introspection_client_id: ClientId | None,
        introspection_client_secret: ClientSecret | None,
        auth_disabled: bool,
    ) -> None:
        """Bind the stores and the IdP port; all configuration is explicit."""
        self._sessions = sessions
        self._oidc = oidc_provider
        self._issuer = issuer
        self._audience = audience
        self._introspection_client_id = introspection_client_id
        self._introspection_client_secret = introspection_client_secret
        self._auth_disabled = auth_disabled

    def authenticate(
        self,
        *,
        session_cookie: str | None,
        authorization: str | None,
        now: datetime,
    ) -> Principal:
        """Resolve the principal of one request or raise the typed UnauthorizedError."""
        if self._auth_disabled:
            logger.debug("credentials.dev_bypass", subject=DEV_BYPASS_SUBJECT)
            return Principal(subject=DEV_BYPASS_SUBJECT, via=CredentialKind.DEV_BYPASS)
        if authorization is not None:
            return self._authenticate_bearer(authorization=authorization, now=now)
        if session_cookie:
            return self._authenticate_session(session_cookie=session_cookie, now=now)
        raise UnauthorizedError(
            reason=REASON_MISSING_CREDENTIALS, detail="no session cookie and no Bearer token"
        )

    def _authenticate_session(self, *, session_cookie: str, now: datetime) -> Principal:
        session = self._sessions.get_session(session_id=SessionId(session_cookie), now=now)
        if session is None:
            raise UnauthorizedError(
                reason=REASON_INVALID_SESSION, detail="unknown or expired session"
            )
        return Principal(subject=session.subject, via=CredentialKind.SESSION_COOKIE)

    def _authenticate_bearer(self, *, authorization: str, now: datetime) -> Principal:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != BEARER_SCHEME or not token.strip():
            raise UnauthorizedError(
                reason=REASON_UNSUPPORTED_SCHEME,
                detail="expected 'Authorization: Bearer <token>'",
            )
        token = token.strip()
        if token.count(".") == oidc.JWT_SEGMENT_COUNT - 1:
            return self._authenticate_jwt(token=AccessToken(token), now=now)
        return self._authenticate_pat(token=token)

    def _authenticate_jwt(self, *, token: AccessToken, now: datetime) -> Principal:
        if self._oidc is None or self._issuer is None or self._audience is None:
            raise UnauthorizedError(
                reason=REASON_AUTH_NOT_CONFIGURED,
                detail="Bearer JWT validation is not configured on this instance",
            )
        try:
            jwk_n, jwk_e = oidc.rs256_key_from_jwks(jwks=self._oidc.jwks())
            claims = oidc.validate_access_token(
                token=token,
                issuer=self._issuer,
                client_id=self._audience,
                jwk_n=jwk_n,
                jwk_e=jwk_e,
                now=now,
            )
        except InvalidTokenError, AuthError:
            raise UnauthorizedError(
                reason=REASON_INVALID_BEARER_TOKEN, detail="Bearer JWT rejected"
            ) from None
        subject = claims.get("sub")
        if not isinstance(subject, str):
            raise UnauthorizedError(
                reason=REASON_INVALID_BEARER_TOKEN, detail="access token carries no subject"
            )
        return Principal(subject=Subject(subject), via=CredentialKind.BEARER_JWT)

    def _authenticate_pat(self, *, token: str) -> Principal:
        if (
            self._oidc is None
            or self._introspection_client_id is None
            or self._introspection_client_secret is None
        ):
            raise UnauthorizedError(
                reason=REASON_AUTH_NOT_CONFIGURED,
                detail="PAT introspection is not configured on this instance",
            )
        try:
            result = self._oidc.introspect(
                token=token,
                client_id=self._introspection_client_id,
                client_secret=self._introspection_client_secret,
            )
        except IntrospectionError as error:
            raise UnauthorizedError(
                reason=REASON_INVALID_BEARER_TOKEN, detail="PAT introspection failed"
            ) from error
        if result.get("active") is not True:
            raise UnauthorizedError(reason=REASON_INVALID_BEARER_TOKEN, detail="PAT is not active")
        subject = result.get("sub") or result.get("username")
        if not isinstance(subject, str):
            raise UnauthorizedError(
                reason=REASON_INVALID_BEARER_TOKEN, detail="introspection carried no subject"
            )
        return Principal(subject=Subject(subject), via=CredentialKind.BEARER_PAT)

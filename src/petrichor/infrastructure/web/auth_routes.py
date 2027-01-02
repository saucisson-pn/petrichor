"""Auth routes (RB-19/M3): /v1/auth/login|callback|logout|csrf, fail-closed without AUTH_ISSUER."""

from __future__ import annotations

import os
import secrets
from datetime import UTC, datetime
from http import HTTPStatus
from typing import TYPE_CHECKING, NoReturn

import structlog
from fastapi.responses import RedirectResponse

from petrichor.infrastructure.web.review import (
    INTERNAL_ERROR_DETAIL,
    INTERNAL_ERROR_STATUS_CODE,
    INTERNAL_ERROR_TITLE,
    ProblemJsonError,
)
from petrichor.models.auth import (
    LOGIN_BINDING_COOKIE,
    LOGIN_BINDING_COOKIE_PATH,
    PENDING_LOGIN_TTL_SECONDS,
    AuthSettings,
    BrowserBinding,
    ClientId,
    ClientSecret,
    CodeVerifier,
    DiscoveryDocument,
    DiscoveryError,
    DuplicatePendingLoginError,
    InvalidPendingLoginError,
    IssuerUrl,
    Nonce,
    RedirectUri,
    ReturnTo,
    State,
)
from petrichor.services import oidc
from petrichor.services import sessions as session_service

if TYPE_CHECKING:
    from fastapi import APIRouter

    from petrichor.models.auth import PendingLogin
    from petrichor.services.ports import OidcProvider, PendingLoginStore, SessionStore

logger = structlog.get_logger(__name__)

AUTH_ISSUER_ENV = "AUTH_ISSUER"
AUTH_CLIENT_ID_ENV = "AUTH_CLIENT_ID"
AUTH_CLIENT_SECRET_ENV = "AUTH_CLIENT_SECRET"  # noqa: S105 - env var name, not a secret
AUTH_REDIRECT_URI_ENV = "AUTH_REDIRECT_URI"
AUTH_CREDENTIAL_COUNT = 3
DEFAULT_REDIRECT_URI = "https://petrichor.linard.fr/v1/auth/callback"
AUTH_SETTINGS_DISABLED_EVENT = "auth.settings.disabled"
AUTH_SETTINGS_REJECTED_EVENT = "auth.settings.rejected"
AUTH_SETTINGS_RESOLVED_EVENT = "auth.settings.resolved"
AUTH_LOGIN_DISCOVERED_EVENT = "auth.login.discovered"
AUTH_LOGIN_BINDING_COOKIE_SET_EVENT = "auth.login.binding_cookie_set"
UI_RETURN_PATH = ReturnTo("/ui/")
"""The SPA entry point the login flow returns to (app.py mounts the UI at /ui)."""


def _random_bytes() -> bytes:
    """The boundary entropy source injected into the pure OIDC services."""
    return secrets.token_bytes(oidc.PKCE_VERIFIER_BYTES)


def _browser_binding_bytes() -> bytes:
    """Read the entropy required for the initiating-browser login cookie."""
    return secrets.token_bytes(session_service.BROWSER_BINDING_BYTES)


def auth_settings() -> AuthSettings | None:
    """Read the AUTH_* env contract; None when the issuer is unset (fail closed)."""
    issuer = os.environ.get(AUTH_ISSUER_ENV)
    client_id = os.environ.get(AUTH_CLIENT_ID_ENV)
    client_secret = os.environ.get(AUTH_CLIENT_SECRET_ENV)
    if not issuer or not client_id or not client_secret:
        missing = [
            name
            for name, value in (
                (AUTH_ISSUER_ENV, issuer),
                (AUTH_CLIENT_ID_ENV, client_id),
                (AUTH_CLIENT_SECRET_ENV, client_secret),
            )
            if not value
        ]
        if len(missing) == AUTH_CREDENTIAL_COUNT:
            logger.debug(AUTH_SETTINGS_DISABLED_EVENT)
        else:
            logger.warning(
                AUTH_SETTINGS_REJECTED_EVENT,
                reason="incomplete_configuration",
                missing=missing,
            )
        return None
    logger.debug(AUTH_SETTINGS_RESOLVED_EVENT)
    return AuthSettings(
        issuer=IssuerUrl(issuer),
        client_id=ClientId(client_id),
        client_secret=ClientSecret(client_secret),
        redirect_uri=RedirectUri(os.environ.get(AUTH_REDIRECT_URI_ENV, DEFAULT_REDIRECT_URI)),
    )


def _route_error(
    *,
    status_code: int,
    detail: str,
    event: str,
    reason: str,
    cause: Exception | None = None,
) -> NoReturn:
    """Log a rejected request without credentials, then raise its typed HTTP error."""
    logger.warning(event, reason=reason)
    error = ProblemJsonError(status_code=status_code, detail=detail)
    if cause is not None:
        raise error from cause
    raise error


def _internal_route_error(*, event: str, reason: str, cause: Exception) -> NoReturn:
    """Log an internal failure with safe context and return the redacted 500."""
    logger.error(event, reason=reason, error_type=type(cause).__name__)
    raise ProblemJsonError(
        status_code=INTERNAL_ERROR_STATUS_CODE,
        title=INTERNAL_ERROR_TITLE,
        detail=INTERNAL_ERROR_DETAIL,
    ) from cause


def _auth_unavailable() -> ProblemJsonError:
    """The fail-closed error: auth is not configured on this instance."""
    logger.warning("auth.request.rejected", reason="not_configured")
    return ProblemJsonError(status_code=HTTPStatus.UNAUTHORIZED, detail="auth not configured")


def _discovery_document(*, oidc_client: OidcProvider) -> DiscoveryDocument:
    """Resolve discovery or map the provider failure to the documented 502 payload."""
    try:
        return oidc_client.discovery()
    except DiscoveryError as error:
        _route_error(
            status_code=HTTPStatus.BAD_GATEWAY,
            detail=str(error),
            event="auth.discovery.rejected",
            reason="discovery_failed",
            cause=error,
        )


def _create_pending_transaction(
    *,
    pending: PendingLoginStore,
    state: State,
    browser_binding: BrowserBinding,
    nonce: Nonce,
    code_verifier: CodeVerifier,
    now: datetime,
) -> PendingLogin:
    """Build and persist one transaction, mapping its typed failures."""
    try:
        transaction = session_service.create_pending_login(
            state=state,
            browser_binding=browser_binding,
            nonce=nonce,
            code_verifier=code_verifier,
            return_to=UI_RETURN_PATH,
            now=now,
        )
        pending.create_pending_login(pending=transaction)
    except DuplicatePendingLoginError as error:
        _route_error(
            status_code=HTTPStatus.CONFLICT,
            detail=str(error),
            event="auth.login.rejected",
            reason="duplicate_pending_login",
            cause=error,
        )
    except InvalidPendingLoginError as error:
        _internal_route_error(
            event="auth.login.failed",
            reason="invalid_pending_login",
            cause=error,
        )
    return transaction


def register_auth_routes(
    router_target: APIRouter,
    *,
    sessions: SessionStore,
    pending: PendingLoginStore,
    oidc_client: OidcProvider | None = None,
) -> None:
    """Attach the OIDC auth endpoints; without AUTH_* settings every one 401s (fail closed)."""
    settings = auth_settings()

    @router_target.get("/auth/login")
    def login() -> RedirectResponse:
        """Start the Authorization Code + PKCE flow."""
        if settings is None or oidc_client is None:
            raise _auth_unavailable()
        now = datetime.now(UTC)
        state = oidc.generate_state(entropy=_random_bytes)
        nonce = oidc.generate_nonce(entropy=_random_bytes)
        code_verifier = oidc.generate_code_verifier(entropy=_random_bytes)
        browser_binding = session_service.generate_browser_binding(entropy=_browser_binding_bytes)
        logger.debug("auth.login.started")
        discovery = _discovery_document(oidc_client=oidc_client)
        logger.debug(AUTH_LOGIN_DISCOVERED_EVENT)
        _create_pending_transaction(
            pending=pending,
            state=state,
            browser_binding=browser_binding,
            nonce=nonce,
            code_verifier=code_verifier,
            now=now,
        )
        url = oidc.build_authorize_url(
            authorization_endpoint=discovery.authorization_endpoint,
            client_id=settings.client_id,
            redirect_uri=settings.redirect_uri,
            state=state,
            nonce=nonce,
            code_challenge=oidc.code_challenge_s256(code_verifier=code_verifier),
        )
        response = RedirectResponse(url, status_code=HTTPStatus.SEE_OTHER)
        response.set_cookie(
            key=LOGIN_BINDING_COOKIE,
            value=str(browser_binding),
            httponly=True,
            samesite="lax",
            secure=True,
            max_age=PENDING_LOGIN_TTL_SECONDS,
            path=LOGIN_BINDING_COOKIE_PATH,
        )
        logger.debug(AUTH_LOGIN_BINDING_COOKIE_SET_EVENT)
        return response

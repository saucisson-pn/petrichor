"""Auth routes (RB-19/M3): /v1/auth/login|callback|logout|csrf, fail-closed without AUTH_ISSUER."""

from __future__ import annotations

import os
import secrets
from datetime import UTC, datetime
from http import HTTPStatus
from typing import TYPE_CHECKING, Annotated, NoReturn

import structlog
from fastapi import APIRouter, Cookie, Header, Query, Response
from fastapi.responses import JSONResponse, RedirectResponse

from petrichor.infrastructure.web.review import (
    INTERNAL_ERROR_DETAIL,
    INTERNAL_ERROR_STATUS_CODE,
    INTERNAL_ERROR_TITLE,
    ProblemJsonError,
)
from petrichor.models.auth import (
    CSRF_HEADER,
    JWT_ALGORITHM,
    LOGIN_BINDING_COOKIE,
    LOGIN_BINDING_COOKIE_PATH,
    PENDING_LOGIN_TTL_SECONDS,
    SESSION_COOKIE,
    SESSION_ID_BYTES,
    SESSION_TTL_SECONDS,
    AuthorizationCode,
    AuthSettings,
    BrowserBinding,
    ClientId,
    ClientSecret,
    CodeExchangeError,
    CodeVerifier,
    CsrfToken,
    DiscoveryDocument,
    DiscoveryError,
    DuplicatePendingLoginError,
    DuplicateSessionError,
    InvalidPendingLoginError,
    InvalidSessionError,
    InvalidTokenError,
    IssuerUrl,
    JwkExponent,
    JwkModulus,
    Nonce,
    RedirectUri,
    ReturnTo,
    SessionId,
    State,
)
from petrichor.services import oidc
from petrichor.services import sessions as session_service

if TYPE_CHECKING:
    from petrichor.models.auth import PendingLogin, WebSession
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
POST_LOGOUT_URI = "https://petrichor.linard.fr/ui/"
UI_RETURN_PATH = ReturnTo("/ui/")
"""The SPA entry point the login flow returns to (app.py mounts the UI at /ui)."""


def _random_bytes() -> bytes:
    """The boundary entropy source injected into the pure OIDC services."""
    return secrets.token_bytes(oidc.PKCE_VERIFIER_BYTES)


def _csrf_bytes() -> bytes:
    """Read exactly the entropy length required by the CSRF token contract."""
    return secrets.token_bytes(session_service.CSRF_TOKEN_BYTES)


def _browser_binding_bytes() -> bytes:
    """Read the entropy required for the initiating-browser login cookie."""
    return secrets.token_bytes(session_service.BROWSER_BINDING_BYTES)


def _new_session_id() -> SessionId:
    """Generate a full-length opaque session id from the boundary entropy source."""
    return SessionId(secrets.token_hex(SESSION_ID_BYTES))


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


def _complete_login(
    *,
    oidc_client: OidcProvider,
    sessions: SessionStore,
    settings: AuthSettings,
    pending_login: PendingLogin,
    code: AuthorizationCode,
    now: datetime,
) -> WebSession:
    """Exchange the code, validate the id_token, create the server-side session."""
    try:
        id_token = oidc_client.exchange_code(
            code=code,
            code_verifier=pending_login.code_verifier,
            redirect_uri=settings.redirect_uri,
            client_id=settings.client_id,
            client_secret=settings.client_secret,
        )
        logger.debug("auth.code_exchanged")
        jwk_n, jwk_e = _rs256_key(oidc_client)
        claims = oidc.validate_id_token(
            token=id_token,
            issuer=settings.issuer,
            client_id=settings.client_id,
            nonce=pending_login.nonce,
            jwk_n=jwk_n,
            jwk_e=jwk_e,
            now=now,
        )
        logger.debug("auth.token_validated")
    except CodeExchangeError as error:
        _route_error(
            status_code=HTTPStatus.BAD_REQUEST,
            detail=str(error),
            event="auth.callback.rejected",
            reason="code_exchange",
            cause=error,
        )
    except InvalidTokenError as error:
        _route_error(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail=str(error),
            event="auth.callback.rejected",
            reason="invalid_token",
            cause=error,
        )
    except DiscoveryError as error:
        _route_error(
            status_code=HTTPStatus.BAD_GATEWAY,
            detail=str(error),
            event="auth.callback.rejected",
            reason="discovery",
            cause=error,
        )
    subject = claims.subject
    if subject is None:
        _route_error(
            status_code=HTTPStatus.BAD_GATEWAY,
            detail="id_token carries no subject",
            event="auth.callback.rejected",
            reason="missing_subject",
        )
    try:
        session = session_service.create_session(
            store=sessions,
            subject=subject,
            id_token=id_token,
            session_id=_new_session_id(),
            csrf_token=session_service.generate_csrf_token(entropy=_csrf_bytes),
            now=now,
        )
    except DuplicateSessionError as error:
        _route_error(
            status_code=HTTPStatus.CONFLICT,
            detail=str(error),
            event="auth.callback.rejected",
            reason="duplicate_session",
            cause=error,
        )
    except InvalidSessionError as error:
        _internal_route_error(
            event="auth.callback.failed",
            reason="invalid_session",
            cause=error,
        )
    logger.debug("auth.session.created")
    return session


def _live_session(*, cookie_value: SessionId | None, sessions: SessionStore) -> WebSession | None:
    """Resolve the session cookie to a live session, or None."""
    if cookie_value is None:
        return None
    return sessions.get_session(session_id=cookie_value, now=datetime.now(UTC))


def _csrf_response(*, cookie_value: SessionId | None, sessions: SessionStore) -> Response:
    """Body of GET /auth/csrf: the live session's token for the same-origin UI."""
    session = _live_session(cookie_value=cookie_value, sessions=sessions)
    if session is None:
        _route_error(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail="no live session",
            event="auth.csrf.rejected",
            reason="no_live_session",
        )
    logger.debug("auth.csrf.issued")
    return JSONResponse({"csrf_token": str(session.csrf_token)})


def _logout_response(
    *,
    presented_token: CsrfToken | None,
    cookie_value: SessionId | None,
    sessions: SessionStore,
    oidc_client: OidcProvider,
) -> Response:
    """Body of POST /auth/logout: CSRF-checked session destruction + IdP redirect."""
    session = _live_session(cookie_value=cookie_value, sessions=sessions)
    if session is None:
        _route_error(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail="no live session",
            event="auth.logout.rejected",
            reason="no_live_session",
        )
    if presented_token is None or not secrets.compare_digest(
        str(presented_token), str(session.csrf_token)
    ):
        _route_error(
            status_code=HTTPStatus.FORBIDDEN,
            detail="invalid CSRF token",
            event="auth.logout.rejected",
            reason="invalid_csrf",
        )
    discovery = _discovery_document(oidc_client=oidc_client)
    sessions.delete_session(session_id=session.session_id)
    url = oidc.build_end_session_url(
        end_session_endpoint=discovery.end_session_endpoint,
        id_token_hint=session.id_token,
        post_logout_redirect_uri=RedirectUri(POST_LOGOUT_URI),
    )
    logger.debug("auth.logout.completed")
    response = RedirectResponse(url, status_code=HTTPStatus.SEE_OTHER)
    response.delete_cookie(SESSION_COOKIE)
    return response


def _rs256_key(oidc_client: OidcProvider) -> tuple[JwkModulus, JwkExponent]:
    """Extract the RS256 verification key (n, e) from the parsed JWKS."""
    key = next((key for key in oidc_client.jwks().keys if key.alg == JWT_ALGORITHM), None)
    if key is None:
        raise DiscoveryError("JWKS carries no usable RS256 key")
    return key.n, key.e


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


def _consume_pending_transaction(
    *,
    pending: PendingLoginStore,
    state: State,
    browser_binding: BrowserBinding | None,
    now: datetime,
) -> PendingLogin | None:
    """Require the browser cookie before atomically consuming the transaction."""
    if browser_binding is None:
        _route_error(
            status_code=HTTPStatus.BAD_REQUEST,
            detail="missing login binding",
            event="auth.callback.rejected",
            reason="missing_browser_binding",
        )
    return pending.pop_pending_login(
        state=state,
        browser_binding=browser_binding,
        now=now,
    )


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
    def login() -> Response:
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

    @router_target.get("/auth/callback")
    def callback(
        code: Annotated[AuthorizationCode, Query(...)],
        state: Annotated[State, Query(...)],
        login_binding: Annotated[BrowserBinding | None, Cookie(alias=LOGIN_BINDING_COOKIE)] = None,
    ) -> Response:
        """Exchange the code, validate the id_token, create the session, set the cookie."""
        if settings is None or oidc_client is None:
            raise _auth_unavailable()
        now = datetime.now(UTC)
        pending_login = _consume_pending_transaction(
            pending=pending,
            state=state,
            browser_binding=login_binding,
            now=now,
        )
        if pending_login is None:
            raise ProblemJsonError(
                status_code=HTTPStatus.BAD_REQUEST, detail="unknown or expired state"
            )
        session = _complete_login(
            oidc_client=oidc_client,
            sessions=sessions,
            settings=settings,
            pending_login=pending_login,
            code=code,
            now=now,
        )
        logger.debug("auth.callback.completed", subject=session.subject)
        response = RedirectResponse(pending_login.return_to, status_code=HTTPStatus.SEE_OTHER)
        response.delete_cookie(
            key=LOGIN_BINDING_COOKIE,
            path=LOGIN_BINDING_COOKIE_PATH,
        )
        response.set_cookie(
            key=SESSION_COOKIE,
            value=str(session.session_id),
            httponly=True,
            samesite="lax",
            secure=True,
            max_age=SESSION_TTL_SECONDS,
        )
        return response

    @router_target.get("/auth/csrf")
    def csrf(
        petrichor_session: Annotated[SessionId | None, Cookie(alias=SESSION_COOKIE)] = None,
    ) -> Response:
        """Return the live session's CSRF token to the same-origin UI (consumed by RB-21)."""
        if settings is None:
            raise _auth_unavailable()
        return _csrf_response(cookie_value=petrichor_session, sessions=sessions)

    @router_target.post("/auth/logout")
    def logout(
        csrf_token: Annotated[CsrfToken | None, Header(alias=CSRF_HEADER)] = None,
        petrichor_session: Annotated[SessionId | None, Cookie(alias=SESSION_COOKIE)] = None,
    ) -> Response:
        """RP-initiated logout: POST + session-bound CSRF token (OWASP synchronizer pattern).

        A cross-site form cannot set the custom header, and SameSite=Lax already
        withholds the cookie on cross-site POSTs; the token check is the primary
        defense (owner decision 2027-01-02, issue #19 Q2).
        """
        if settings is None or oidc_client is None:
            raise _auth_unavailable()
        return _logout_response(
            presented_token=csrf_token,
            cookie_value=petrichor_session,
            sessions=sessions,
            oidc_client=oidc_client,
        )

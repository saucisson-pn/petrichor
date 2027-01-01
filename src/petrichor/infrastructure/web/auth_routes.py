"""Auth routes (RB-19/M3): /v1/auth/login|callback|logout, fail-closed without AUTH_ISSUER."""

import os
import secrets
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

import structlog
from fastapi import APIRouter, Cookie, Query, Response
from fastapi.responses import RedirectResponse

from petrichor.infrastructure.web.review import ProblemJsonError
from petrichor.models.auth import (
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    ClientId,
    ClientSecret,
    CodeExchangeError,
    DiscoveryError,
    IdToken,
    InvalidTokenError,
    IssuerUrl,
    RedirectUri,
    SessionId,
    State,
    Subject,
)
from petrichor.services import oidc
from petrichor.services import sessions as session_service

logger = structlog.get_logger(__name__)


def _random_bytes() -> bytes:
    """The boundary entropy source injected into the pure OIDC services."""
    return secrets.token_bytes(oidc.PKCE_VERIFIER_BYTES)


if TYPE_CHECKING:
    from petrichor.models.auth import WebSession
    from petrichor.services.ports import OidcProvider, SessionStore
    from petrichor.services.sessions import PendingLogin, PendingLoginRegistry

AUTH_ISSUER_ENV = "AUTH_ISSUER"
AUTH_CLIENT_ID_ENV = "AUTH_CLIENT_ID"
AUTH_CLIENT_SECRET_ENV = "AUTH_CLIENT_SECRET"  # noqa: S105 - env var name, not a secret
AUTH_REDIRECT_URI_ENV = "AUTH_REDIRECT_URI"
DEFAULT_REDIRECT_URI = "https://petrichor.linard.fr/v1/auth/callback"
POST_LOGOUT_URI = "https://petrichor.linard.fr/ui/"


def auth_settings() -> dict[str, str] | None:
    """Read the AUTH_* env contract; None when the issuer is unset (fail closed)."""
    issuer = os.environ.get(AUTH_ISSUER_ENV)
    client_id = os.environ.get(AUTH_CLIENT_ID_ENV)
    client_secret = os.environ.get(AUTH_CLIENT_SECRET_ENV)
    if not issuer or not client_id or not client_secret:
        return None
    return {
        "issuer": issuer,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": os.environ.get(AUTH_REDIRECT_URI_ENV, DEFAULT_REDIRECT_URI),
    }


def _auth_unavailable() -> ProblemJsonError:
    """The fail-closed error: auth is not configured on this instance."""
    return ProblemJsonError(status_code=401, detail="auth not configured")


def _complete_login(
    *,
    oidc_client: OidcProvider,
    sessions: SessionStore,
    settings: dict[str, str],
    pending_login: PendingLogin,
    code: str,
    now: datetime,
) -> WebSession:
    """Exchange the code, validate the id_token, create the server-side session."""
    try:
        tokens = oidc_client.exchange_code(
            code=code,
            code_verifier=pending_login.code_verifier,
            redirect_uri=RedirectUri(settings["redirect_uri"]),
            client_id=ClientId(settings["client_id"]),
            client_secret=ClientSecret(settings["client_secret"]),
        )
        raw_id_token = tokens.get("id_token")
        if not isinstance(raw_id_token, str):
            raise CodeExchangeError("token response carries no string id_token")
        id_token = IdToken(raw_id_token)
        jwk_n, jwk_e = _rs256_key(oidc_client)
        claims = oidc.validate_id_token(
            token=id_token,
            issuer=IssuerUrl(settings["issuer"]),
            client_id=ClientId(settings["client_id"]),
            nonce=pending_login.nonce,
            jwk_n=jwk_n,
            jwk_e=jwk_e,
            now=now,
        )
    except CodeExchangeError as error:
        raise ProblemJsonError(status_code=400, detail=str(error)) from error
    except InvalidTokenError as error:
        raise ProblemJsonError(status_code=401, detail=str(error)) from error
    except DiscoveryError as error:
        raise ProblemJsonError(status_code=502, detail=str(error)) from error
    subject = claims.get("sub")
    if not isinstance(subject, str):
        raise ProblemJsonError(status_code=502, detail="id_token carries no subject")
    return session_service.create_session(
        store=sessions,
        subject=Subject(subject),
        id_token=id_token,
        session_id=SessionId(uuid.uuid4().hex),
        now=now,
    )


def _rs256_key(oidc_client: OidcProvider) -> tuple[str, str]:
    """Extract the RS256 verification key (n, e) from the JWKS, typed."""
    jwks = oidc_client.jwks()
    # Justification: untrusted external JSON; n/e are validated as strings below.
    raw_keys = jwks.get("keys")
    if not isinstance(raw_keys, list):
        raise DiscoveryError("JWKS carries no keys list")
    # Justification: untrusted external JSON; n/e are validated as strings below.
    keys = cast("list[dict[str, object]]", raw_keys)
    key = next((k for k in keys if k.get("alg") == "RS256"), None)
    jwk_n = key.get("n") if key else None
    jwk_e = key.get("e") if key else None
    if not isinstance(jwk_n, str) or not isinstance(jwk_e, str):
        raise DiscoveryError("JWKS carries no usable RS256 key")
    return jwk_n, jwk_e


def register_auth_routes(
    router_target: APIRouter,
    *,
    sessions: SessionStore,
    pending: PendingLoginRegistry,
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
        logger.debug("auth.login.started", state=state)
        pending.create(
            state=state, nonce=nonce, code_verifier=code_verifier, return_to="/ui/", now=now
        )
        url = oidc.build_authorize_url(
            authorization_endpoint=oidc_client.discovery()["authorization_endpoint"],
            client_id=ClientId(settings["client_id"]),
            redirect_uri=RedirectUri(settings["redirect_uri"]),
            state=state,
            nonce=nonce,
            code_challenge=oidc.code_challenge_s256(code_verifier=code_verifier),
        )
        return RedirectResponse(url, status_code=303)

    @router_target.get("/auth/callback")
    def callback(
        code: str = Query(...),
        state: str = Query(...),
    ) -> Response:
        """Exchange the code, validate the id_token, create the session, set the cookie."""
        if settings is None or oidc_client is None:
            raise _auth_unavailable()
        now = datetime.now(UTC)
        pending_login = pending.pop(state=State(state), now=now)
        if pending_login is None:
            raise ProblemJsonError(status_code=400, detail="unknown or expired state")
        session = _complete_login(
            oidc_client=oidc_client,
            sessions=sessions,
            settings=settings,
            pending_login=pending_login,
            code=code,
            now=now,
        )
        logger.debug("auth.callback.completed", subject=session.subject)
        response = RedirectResponse(pending_login.return_to, status_code=303)
        response.set_cookie(
            SESSION_COOKIE,
            str(session.session_id),
            httponly=True,
            samesite="lax",
            secure=True,
            max_age=SESSION_TTL_SECONDS,
        )
        return response

    @router_target.get("/auth/logout")
    def logout(
        petrichor_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> Response:
        """RP-initiated logout: destroy the session, redirect to the IdP end-session."""
        if settings is None or oidc_client is None:
            raise _auth_unavailable()
        session = None
        if petrichor_session:
            session_id = SessionId(petrichor_session)
            session = sessions.get_session(session_id=session_id, now=datetime.now(UTC))
            sessions.delete_session(session_id=session_id)
        url = oidc.build_end_session_url(
            end_session_endpoint=oidc_client.discovery()["end_session_endpoint"],
            id_token_hint=session.id_token if session else "",
            post_logout_redirect_uri=POST_LOGOUT_URI,
        )
        logger.debug("auth.logout.completed", had_session=session is not None)
        response = RedirectResponse(url, status_code=303)
        response.delete_cookie(SESSION_COOKIE)
        return response

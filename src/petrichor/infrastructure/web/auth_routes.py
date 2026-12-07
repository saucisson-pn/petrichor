"""Auth routes (RB-19/M3): /v1/auth/login|callback|logout, fail-closed without AUTH_ISSUER."""

import os
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

from fastapi import APIRouter, Cookie, HTTPException, Query, Response
from fastapi.responses import RedirectResponse

from petrichor.models.auth import (
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    ClientId,
    IssuerUrl,
    SessionId,
)
from petrichor.services import oidc
from petrichor.services import sessions as session_service

if TYPE_CHECKING:
    from petrichor.infrastructure.oidc_client import OidcClient
    from petrichor.services.ports import SessionStore
    from petrichor.services.sessions import PendingLoginRegistry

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


def register_auth_routes(
    router_target: APIRouter,
    *,
    sessions: SessionStore,
    pending: PendingLoginRegistry,
    oidc_client: OidcClient | None = None,
) -> None:
    """Attach the OIDC auth endpoints; without settings they 401 (fail closed)."""
    settings = auth_settings()

    @router_target.get("/auth/login")
    def login() -> Response:
        """Start the Authorization Code + PKCE flow."""
        if settings is None or oidc_client is None:
            raise HTTPException(status_code=401, detail="auth not configured")
        now = datetime.now(UTC)
        state = oidc.generate_state()
        nonce = oidc.generate_state()
        verifier = oidc.generate_code_verifier()
        pending.create(state=state, nonce=nonce, code_verifier=verifier, return_to="/ui/", now=now)
        url = oidc.build_authorize_url(
            authorization_endpoint=oidc_client.discovery()["authorization_endpoint"],
            client_id=ClientId(settings["client_id"]),
            redirect_uri=settings["redirect_uri"],
            state=state,
            nonce=nonce,
            code_challenge=oidc.code_challenge_s256(code_verifier=verifier),
        )
        return RedirectResponse(url, status_code=303)

    @router_target.get("/auth/callback")
    def callback(
        code: str = Query(...),
        state: str = Query(...),
    ) -> Response:
        """Exchange the code, validate the id_token, create the session, set the cookie."""
        if settings is None or oidc_client is None:
            raise HTTPException(status_code=401, detail="auth not configured")
        now = datetime.now(UTC)
        pending_login = pending.pop(state=state, now=now)
        if pending_login is None:
            raise HTTPException(status_code=400, detail="unknown or expired state")
        tokens = oidc_client.exchange_code(
            code=code,
            code_verifier=pending_login.code_verifier,
            redirect_uri=settings["redirect_uri"],
            client_id=ClientId(settings["client_id"]),
            client_secret=settings["client_secret"],
        )
        id_token = str(tokens["id_token"])
        jwks = oidc_client.jwks()
        keys = cast("list[dict[str, object]]", jwks["keys"])
        key = next(k for k in keys if k.get("alg") == "RS256")
        claims = oidc.validate_id_token(
            token=id_token,
            issuer=IssuerUrl(settings["issuer"]),
            client_id=ClientId(settings["client_id"]),
            nonce=pending_login.nonce,
            jwk_n=str(key["n"]),
            jwk_e=str(key["e"]),
            now=now,
        )
        session = session_service.create_session(
            store=sessions, subject=str(claims["sub"]), id_token=id_token, now=now
        )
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
            raise HTTPException(status_code=401, detail="auth not configured")
        if petrichor_session:
            session = sessions.get_session(
                session_id=SessionId(petrichor_session), now=datetime.now(UTC)
            )
            sessions.delete_session(session_id=SessionId(petrichor_session))
        else:
            session = None
        url = oidc.build_end_session_url(
            end_session_endpoint=oidc_client.discovery()["end_session_endpoint"],
            id_token_hint=session.id_token if session else "",
            post_logout_redirect_uri=POST_LOGOUT_URI,
        )
        response = RedirectResponse(url, status_code=303)
        response.delete_cookie(SESSION_COOKIE)
        return response

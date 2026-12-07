"""FastAPI application factory (RB-02/RB-03).

The API serves under /v1/ and the built frontend under /ui/ (no URL gap).
"""

import os
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from petrichor.infrastructure.oidc_client import OidcClient
from petrichor.infrastructure.store.memory import create_in_memory_store
from petrichor.infrastructure.store.postgres import create_postgres_store
from petrichor.infrastructure.web.auth_routes import auth_settings, register_auth_routes
from petrichor.infrastructure.web.credentials import make_require_principal
from petrichor.infrastructure.web.review import ProblemJsonError, register_review_routes
from petrichor.models.auth import ClientId, ClientSecret, IssuerUrl
from petrichor.models.primitives import DatabaseUrl
from petrichor.services import health
from petrichor.services.credentials import CredentialsService
from petrichor.services.sessions import PendingLoginRegistry

if TYPE_CHECKING:
    from petrichor.services.ports import AppStore

API_PREFIX = "/v1"
AUTH_DISABLED_ENV = "AUTH_DISABLED"
PETRICHOR_ENV_ENV = "PETRICHOR_ENV"
PRODUCTION_ENV = "production"
AUTH_INTROSPECTION_CLIENT_ID_ENV = "AUTH_INTROSPECTION_CLIENT_ID"
AUTH_INTROSPECTION_CLIENT_SECRET_ENV = "AUTH_INTROSPECTION_CLIENT_SECRET"  # noqa: S105 - env var name, not a secret
UI_PREFIX = "/ui"
DEFAULT_UI_DIR = Path(__file__).resolve().parents[4] / "web" / "dist"


def _default_store() -> AppStore:
    """Pick the store: PostgreSQL when DATABASE_URL is set, in-memory otherwise."""
    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        return create_postgres_store(database_url=DatabaseUrl(database_url))
    return create_in_memory_store()


def create_app(
    *,
    ui_dir: Path | None = DEFAULT_UI_DIR,
    store: AppStore | None = None,
) -> FastAPI:
    """Build the petrichor application: versioned API plus the /ui/ build."""
    app = FastAPI(title="petrichor", version="0.1.0")
    api_router = APIRouter(prefix=API_PREFIX)

    @api_router.get("/health")
    def health_check() -> JSONResponse:
        """Liveness probe: always 200 with the service status."""
        return JSONResponse({"status": health.status()})

    resolved_store = store if store is not None else _default_store()
    auth_disabled = os.environ.get(AUTH_DISABLED_ENV, "").lower() in ("1", "true")
    if auth_disabled and os.environ.get(PETRICHOR_ENV_ENV, "").lower() == PRODUCTION_ENV:
        raise RuntimeError(
            "AUTH_DISABLED=1 is the local-dev bypass and is refused when "
            f"{PETRICHOR_ENV_ENV}=production"
        )
    settings = auth_settings()
    oidc_client = OidcClient(issuer=IssuerUrl(settings["issuer"])) if settings else None
    credentials = CredentialsService(
        sessions=resolved_store,
        oidc_provider=oidc_client,
        issuer=IssuerUrl(settings["issuer"]) if settings else None,
        audience=ClientId(settings["client_id"]) if settings else None,
        introspection_client_id=(
            ClientId(os.environ["AUTH_INTROSPECTION_CLIENT_ID"])
            if os.environ.get(AUTH_INTROSPECTION_CLIENT_ID_ENV)
            else None
        ),
        introspection_client_secret=(
            ClientSecret(os.environ["AUTH_INTROSPECTION_CLIENT_SECRET"])
            if os.environ.get(AUTH_INTROSPECTION_CLIENT_SECRET_ENV)
            else None
        ),
        auth_disabled=auth_disabled,
    )
    require_principal = make_require_principal(credentials)
    register_review_routes(
        api_router, store=resolved_store, dependencies=[Depends(require_principal)]
    )
    register_auth_routes(
        api_router,
        sessions=resolved_store,
        pending=PendingLoginRegistry(),
        oidc_client=oidc_client,
    )
    app.include_router(api_router)

    @app.exception_handler(ProblemJsonError)
    def _problem_json_handler(_request: Request, exc: ProblemJsonError) -> JSONResponse:
        """Render typed errors as RFC 7807 problem+json."""
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "type": "about:blank",
                "title": exc.title,
                "detail": exc.detail,
                **({"reason": exc.reason} if exc.reason else {}),
            },
            media_type="application/problem+json",
        )

    if ui_dir is not None and ui_dir.is_dir():
        app.mount(UI_PREFIX, StaticFiles(directory=ui_dir, html=True), name="ui")

    return app

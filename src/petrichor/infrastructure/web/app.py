"""FastAPI application factory (RB-02/RB-03).

The API serves under /v1/ and the built frontend under /ui/ (no URL gap).
"""

import os
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import structlog
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from petrichor.infrastructure.oidc_client import HTTP_TIMEOUT_SECONDS, OidcClient
from petrichor.infrastructure.store.memory import create_in_memory_store
from petrichor.infrastructure.store.postgres import create_postgres_store
from petrichor.infrastructure.web.auth_routes import auth_settings, register_auth_routes
from petrichor.infrastructure.web.review import (
    ProblemJsonError,
    register_review_routes,
)
from petrichor.models.auth import AuthConfigurationError
from petrichor.models.primitives import DatabaseUrl
from petrichor.services import health

if TYPE_CHECKING:
    from petrichor.services.ports import AppStore

API_PREFIX = "/v1"
UI_PREFIX = "/ui"
DEFAULT_UI_DIR = Path(__file__).resolve().parents[4] / "web" / "dist"
APP_STORE_SELECTED_EVENT = "app.store.selected"
APP_STORE_REJECTED_EVENT = "app.store.rejected"

logger = structlog.get_logger(__name__)


def _default_store(*, auth_configured: bool) -> AppStore:
    """Require durable configuration for AUTH; memory is only an explicit test choice."""
    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        return create_postgres_store(database_url=DatabaseUrl(database_url))
    if auth_configured:
        logger.error(APP_STORE_REJECTED_EVENT, reason="durable_store_required")
        raise AuthConfigurationError(
            "AUTH_* requires DATABASE_URL when no store is explicitly injected"
        )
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

    settings = auth_settings()
    resolved_store = (
        store if store is not None else _default_store(auth_configured=settings is not None)
    )
    logger.debug(
        APP_STORE_SELECTED_EVENT,
        backend=type(resolved_store).__name__,
        injected=store is not None,
    )
    register_review_routes(api_router, store=resolved_store)
    register_auth_routes(
        api_router,
        sessions=resolved_store,
        pending=resolved_store,
        oidc_client=(
            OidcClient(
                issuer=settings.issuer,
                http_client=httpx.Client(timeout=HTTP_TIMEOUT_SECONDS),
            )
            if settings
            else None
        ),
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
                "status": exc.status_code,
                "detail": exc.detail,
            },
            media_type="application/problem+json",
        )

    if ui_dir is not None and ui_dir.is_dir():
        app.mount(UI_PREFIX, StaticFiles(directory=ui_dir, html=True), name="ui")

    return app

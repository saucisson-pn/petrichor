"""FastAPI application factory (RB-02/RB-03).

The API serves under /v1/ and the built frontend under /ui/ (no URL gap).
"""

import os
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import structlog
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from petrichor.infrastructure.oidc_client import HTTP_TIMEOUT_SECONDS, OidcClient
from petrichor.infrastructure.store.memory import create_in_memory_store
from petrichor.infrastructure.store.postgres import create_postgres_store
from petrichor.infrastructure.web.auth_routes import auth_settings, register_auth_routes
from petrichor.infrastructure.web.review import (
    INTERNAL_ERROR_DETAIL,
    INTERNAL_ERROR_STATUS_CODE,
    INTERNAL_ERROR_TITLE,
    ProblemJsonError,
    register_review_routes,
)
from petrichor.models.auth import (
    LOGIN_BINDING_COOKIE,
    LOGIN_BINDING_COOKIE_PATH,
    AuthConfigurationError,
)
from petrichor.models.primitives import DatabaseUrl
from petrichor.services import health

if TYPE_CHECKING:
    from collections.abc import Mapping

    from petrichor.services.ports import AppStore

API_PREFIX = "/v1"
UI_PREFIX = "/ui"
DEFAULT_UI_DIR = Path(__file__).resolve().parents[4] / "web" / "dist"
APP_STORE_SELECTED_EVENT = "app.store.selected"
APP_STORE_REJECTED_EVENT = "app.store.rejected"
APP_REQUEST_VALIDATION_REJECTED_EVENT = "app.request.validation_rejected"
VALIDATION_STATUS = HTTPStatus.UNPROCESSABLE_ENTITY
VALIDATION_DETAIL = "Request validation failed."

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

    def _problem_response(
        *,
        request: Request,
        exc: ProblemJsonError,
        headers: Mapping[str, str] | None = None,
    ) -> JSONResponse:
        """Render one redacted RFC 7807 response and clear callback binding state."""
        response = JSONResponse(
            status_code=exc.status_code,
            content={
                "type": "about:blank",
                "title": exc.title,
                "status": exc.status_code,
                "detail": exc.detail,
            },
            media_type="application/problem+json",
            headers=headers,
        )
        if request.url.path == f"{API_PREFIX}/auth/callback":
            response.delete_cookie(
                key=LOGIN_BINDING_COOKIE,
                path=LOGIN_BINDING_COOKIE_PATH,
            )
        return response

    @app.exception_handler(ProblemJsonError)
    def _problem_json_handler(request: Request, exc: ProblemJsonError) -> JSONResponse:
        """Render typed errors as RFC 7807 problem+json."""
        return _problem_response(request=request, exc=exc)

    @app.exception_handler(StarletteHTTPException)
    def _framework_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        """Render framework errors as problem+json and preserve headers such as Allow."""
        error = ProblemJsonError(
            status_code=exc.status_code,
            title=str(exc.detail),
            detail=str(exc.detail),
        )
        return _problem_response(request=request, exc=error, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    def _request_validation_handler(request: Request, _exc: RequestValidationError) -> JSONResponse:
        """Reject invalid input without serializing codes, state, cookies or CSRF values."""
        logger.warning(APP_REQUEST_VALIDATION_REJECTED_EVENT, reason="invalid_request")
        error = ProblemJsonError(status_code=VALIDATION_STATUS, detail=VALIDATION_DETAIL)
        return _problem_response(request=request, exc=error)

    @app.exception_handler(Exception)
    def _unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
        """Log safe failure context and render a redacted RFC 7807 response."""
        logger.error(
            "app.request.failed",
            error_type=type(exc).__name__,
            method=request.method,
            path=request.url.path,
            status_code=INTERNAL_ERROR_STATUS_CODE,
        )
        error = ProblemJsonError(
            status_code=INTERNAL_ERROR_STATUS_CODE,
            title=INTERNAL_ERROR_TITLE,
            detail=INTERNAL_ERROR_DETAIL,
        )
        return _problem_response(request=request, exc=error)

    if ui_dir is not None and ui_dir.is_dir():
        app.mount(UI_PREFIX, StaticFiles(directory=ui_dir, html=True), name="ui")

    return app

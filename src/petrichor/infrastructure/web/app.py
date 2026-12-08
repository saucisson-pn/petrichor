"""FastAPI application factory (RB-02/RB-03).

The API serves under /v1/ and the built frontend under /ui/ (no URL gap).
Every error renders as a typed RFC 7807 problem+json document (RB-17):
the review-refusal problem carries its typed payload, and a body that
fails request validation renders as the ``invalid_body`` problem.
"""

import os
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from petrichor.infrastructure.store.memory import create_in_memory_store
from petrichor.infrastructure.store.postgres import create_postgres_store
from petrichor.infrastructure.web.problems import (
    problem_from_request_validation,
    problem_response,
)
from petrichor.infrastructure.web.review import ProblemJsonError, register_review_routes
from petrichor.models.primitives import DatabaseUrl
from petrichor.services import health

if TYPE_CHECKING:
    from petrichor.services.ports import ReviewVerdictStore

API_PREFIX = "/v1"
UI_PREFIX = "/ui"
DEFAULT_UI_DIR = Path(__file__).resolve().parents[4] / "web" / "dist"


def _default_store() -> ReviewVerdictStore:
    """Pick the store: PostgreSQL when DATABASE_URL is set, in-memory otherwise."""
    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        return create_postgres_store(database_url=DatabaseUrl(database_url))
    return create_in_memory_store()


def create_app(
    *,
    ui_dir: Path | None = DEFAULT_UI_DIR,
    store: ReviewVerdictStore | None = None,
) -> FastAPI:
    """Build the petrichor application: versioned API plus the /ui/ build."""
    app = FastAPI(title="petrichor", version="0.1.0")
    api_router = APIRouter(prefix=API_PREFIX)

    @api_router.get("/health")
    def health_check() -> JSONResponse:
        """Liveness probe: always 200 with the service status."""
        return JSONResponse({"status": health.status()})

    register_review_routes(api_router, store=store if store is not None else _default_store())
    app.include_router(api_router)

    @app.exception_handler(ProblemJsonError)
    def _problem_json_handler(_request: Request, exc: ProblemJsonError) -> JSONResponse:
        """Render typed errors as RFC 7807 problem+json (RB-17)."""
        return problem_response(payload=exc.payload)

    @app.exception_handler(RequestValidationError)
    def _request_validation_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Render request-validation failures as the typed invalid-body problem."""
        return problem_response(payload=problem_from_request_validation(errors=exc.errors()))

    if ui_dir is not None and ui_dir.is_dir():
        app.mount(UI_PREFIX, StaticFiles(directory=ui_dir, html=True), name="ui")

    return app

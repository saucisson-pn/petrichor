"""FastAPI application factory (RB-02/RB-03).

The API serves under /v1/ and the built frontend under /ui/ (no URL gap).
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from petrichor.services import health

API_PREFIX = "/v1"
UI_PREFIX = "/ui"
DEFAULT_UI_DIR = Path(__file__).resolve().parents[4] / "web" / "dist"


def create_app(*, ui_dir: Path | None = DEFAULT_UI_DIR) -> FastAPI:
    """Build the petrichor application: versioned API plus the /ui/ build."""
    app = FastAPI(title="petrichor", version="0.1.0")

    @app.get(f"{API_PREFIX}/health")
    def health_check() -> JSONResponse:
        """Liveness probe: always 200 with the service status."""
        return JSONResponse({"status": health.status()})

    if ui_dir is not None and ui_dir.is_dir():
        app.mount(UI_PREFIX, StaticFiles(directory=ui_dir, html=True), name="ui")

    return app

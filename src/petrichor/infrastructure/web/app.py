"""FastAPI application factory (RB-02): the API serves under /v1/."""

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from petrichor.services import health

API_PREFIX = "/v1"


def create_app() -> FastAPI:
    """Build the petrichor API application with its versioned routes."""
    app = FastAPI(title="petrichor", version="0.1.0")

    @app.get(f"{API_PREFIX}/health")
    def health_check() -> JSONResponse:
        """Liveness probe: always 200 with the service status."""
        return JSONResponse({"status": health.status()})

    return app

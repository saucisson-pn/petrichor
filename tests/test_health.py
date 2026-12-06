"""Smoke tests of the onion wiring and the /v1/ API surface (RB-02)."""

from fastapi.testclient import TestClient

from petrichor.infrastructure.web.app import create_app
from petrichor.services import health


def test_status_code_is_zero() -> None:
    """A healthy service exits 0."""
    assert health.status_code() == 0


def test_health_endpoint_answers_under_v1() -> None:
    """GET /v1/health returns 200 with status ok."""
    client = TestClient(create_app())
    response = client.get("/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

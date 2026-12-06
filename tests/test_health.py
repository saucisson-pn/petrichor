"""Smoke tests of the onion wiring and the /v1/ + /ui/ surfaces (RB-02/RB-03)."""

import http.client
import json
import threading
import time
from typing import TYPE_CHECKING

import pytest
import uvicorn

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path

    from fastapi import FastAPI

from petrichor.infrastructure.web.app import create_app
from petrichor.main import resolve_bind
from petrichor.services import health


def _serve(app_factory: Callable[[], FastAPI]) -> Generator[int]:
    """Run an app factory's server on an ephemeral port; yield the port."""
    config = uvicorn.Config(app_factory(), host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    assert server.started, "the test server did not start"
    socket = server.servers[0].sockets[0]
    port = socket.getsockname()[1]
    yield port
    server.should_exit = True
    thread.join(timeout=10)


def _get(port: int, path: str) -> tuple[int, bytes]:
    """Perform a GET against a local test server and return status and body."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", path)
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response.status, body


def test_status_code_is_zero() -> None:
    """A healthy service exits 0."""
    assert health.status_code() == 0


@pytest.fixture
def live_port() -> Generator[int]:
    """Yield the port of a live server running the default app."""
    yield from _serve(create_app)


def test_health_endpoint_answers_under_v1(live_port: int) -> None:
    """GET /v1/health returns 200 with status ok (stdlib client, no new dep)."""
    status, body = _get(live_port, "/v1/health")
    assert status == 200
    assert json.loads(body) == {"status": "ok"}


def test_ui_build_is_served_under_ui_prefix(tmp_path: Path) -> None:
    """A built frontend directory is served under /ui/ (RB-03, no URL gap)."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>petrichor</html>", encoding="utf-8")
    server = _serve(lambda: create_app(ui_dir=dist))
    port = next(server)
    try:
        status, body = _get(port, "/ui/")
        assert status == 200
        assert b"petrichor" in body
    finally:
        server.close()


def test_resolve_bind_reads_env_overrides() -> None:
    """PETRICHOR_HOST/PETRICHOR_PORT override the named defaults (RB-06)."""
    all_interfaces = "0.0.0.0"  # noqa: S104 - the container bind, asserted as data
    assert resolve_bind({}) == ("127.0.0.1", 8080)
    assert resolve_bind({"PETRICHOR_HOST": all_interfaces, "PETRICHOR_PORT": "9090"}) == (
        all_interfaces,
        9090,
    )

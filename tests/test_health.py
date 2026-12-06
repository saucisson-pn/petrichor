"""Smoke tests of the onion wiring and the /v1/ API surface (RB-02)."""

import http.client
import json
import threading
import time
from typing import TYPE_CHECKING

import pytest
import uvicorn

from petrichor.infrastructure.web.app import create_app
from petrichor.services import health

if TYPE_CHECKING:
    from collections.abc import Generator


def test_status_code_is_zero() -> None:
    """A healthy service exits 0."""
    assert health.status_code() == 0


@pytest.fixture
def live_server() -> Generator[str]:
    """Run the API on an ephemeral loopback port; yield its base URL."""
    config = uvicorn.Config(create_app(), host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    assert server.started, "the test server did not start"
    socket = server.servers[0].sockets[0]
    port = socket.getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


def test_health_endpoint_answers_under_v1(live_server: str) -> None:
    """GET /v1/health returns 200 with status ok (stdlib client, no new dep)."""
    host, port_text = live_server.removeprefix("http://").split(":")
    connection = http.client.HTTPConnection(host, int(port_text), timeout=5)
    connection.request("GET", "/v1/health")
    response = connection.getresponse()
    assert response.status == 200
    assert json.loads(response.read()) == {"status": "ok"}
    connection.close()

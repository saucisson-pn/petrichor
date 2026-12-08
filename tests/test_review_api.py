"""Review-verdict API tests (RB-09): record + read through the /v1/ surface."""

import http.client
import json
import os
import threading
import time
from typing import TYPE_CHECKING

import pytest
import uvicorn

from petrichor.infrastructure.store.memory import create_in_memory_store
from petrichor.infrastructure.web.app import create_app

if TYPE_CHECKING:
    from collections.abc import Generator

    from fastapi import FastAPI


@pytest.fixture
def api_port() -> Generator[int]:
    """Serve the app with an isolated in-memory store on an ephemeral port.

    AUTH_DISABLED=1 exercises the RB-20 local-dev bypass so these RB-09 tests
    keep testing the verdict surface, not the credentials middleware (covered
    by tests/test_credentials.py).
    """
    previous = os.environ.get("AUTH_DISABLED")
    os.environ["AUTH_DISABLED"] = "1"
    app: FastAPI = create_app(store=create_in_memory_store())
    if previous is None:
        del os.environ["AUTH_DISABLED"]
    else:
        os.environ["AUTH_DISABLED"] = previous
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    assert server.started, "the test server did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    yield port
    server.should_exit = True
    thread.join(timeout=10)


def _request(
    port: int, method: str, path: str, payload: dict[str, object] | None = None
) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    body = json.dumps(payload) if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, data


def test_post_and_get_verdicts(api_port: int) -> None:
    """A verdict posted is listed back (agent-readable)."""
    status, body = _request(
        port=api_port,
        method="POST",
        path="/v1/review/verdicts",
        payload={
            "pull_request_number": 42,
            "kind": "accept",
            "author": "alban",
            "proposed_tests": ["deploy smoke on daily"],
        },
    )
    assert status == 201
    verdict = json.loads(body)
    assert verdict["pull_request_number"] == 42
    assert verdict["kind"] == "accept"
    status, body = _request(
        port=api_port, method="GET", path="/v1/review/verdicts?pull_request_number=42"
    )
    assert status == 200
    assert [item["verdict_id"] for item in json.loads(body)] == [verdict["verdict_id"]]


def test_refuse_without_reason_is_422(api_port: int) -> None:
    """A refusal without a reason is rejected with a typed 422."""
    status, body = _request(
        port=api_port,
        method="POST",
        path="/v1/review/verdicts",
        payload={"pull_request_number": 42, "kind": "refuse", "author": "alban"},
    )
    assert status == 422
    assert b"reason" in body


def test_verdict_list_is_paginated(api_port: int) -> None:
    """Pagination contract: limit/offset slice, default 50, max 200 cap."""
    for number in range(1, 6):
        status, _ = _request(
            port=api_port,
            method="POST",
            path="/v1/review/verdicts",
            payload={"pull_request_number": number, "kind": "accept", "author": "alban"},
        )
        assert status == 201
    status, body = _request(
        port=api_port, method="GET", path="/v1/review/verdicts?limit=2&offset=1"
    )
    assert status == 200
    assert len(json.loads(body)) == 2
    status, body = _request(port=api_port, method="GET", path="/v1/review/verdicts")
    assert status == 200
    assert len(json.loads(body)) == 5
    status, _ = _request(port=api_port, method="GET", path="/v1/review/verdicts?limit=201")
    assert status == 422

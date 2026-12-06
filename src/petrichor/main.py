"""Entry point layer of petrichor: composition root, the outermost onion layer."""

import os

import uvicorn

from petrichor.infrastructure.web.app import create_app
from petrichor.services import health

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
HOST_ENV = "PETRICHOR_HOST"
PORT_ENV = "PETRICHOR_PORT"
LOG_LEVEL = "info"


def resolve_bind(env: dict[str, str] | None = None) -> tuple[str, int]:
    """Resolve the bind host/port from the environment, with named defaults."""
    environ = os.environ if env is None else env
    host = environ.get(HOST_ENV, DEFAULT_HOST)
    port = int(environ.get(PORT_ENV, str(DEFAULT_PORT)))
    return host, port


def main() -> int:
    """Run the service entry point; returns the process exit code."""
    host, port = resolve_bind()
    uvicorn.run(create_app(), host=host, port=port, log_level=LOG_LEVEL)
    return health.status_code()


if __name__ == "__main__":
    raise SystemExit(main())

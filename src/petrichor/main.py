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


def main() -> int:
    """Run the service entry point; returns the process exit code."""
    uvicorn.run(
        create_app(),
        host=os.environ.get(HOST_ENV, DEFAULT_HOST),
        port=int(os.environ.get(PORT_ENV, str(DEFAULT_PORT))),
        log_level=LOG_LEVEL,
    )
    return health.status_code()


if __name__ == "__main__":
    raise SystemExit(main())

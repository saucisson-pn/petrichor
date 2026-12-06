"""Entry point layer of petrichor: composition root, the outermost onion layer."""

import uvicorn

from petrichor.infrastructure.web.app import create_app
from petrichor.services import health


def main() -> int:
    """Run the service entry point; returns the process exit code."""
    uvicorn.run(create_app(), host="127.0.0.1", port=8080, log_level="info")
    return health.status_code()


if __name__ == "__main__":
    raise SystemExit(main())

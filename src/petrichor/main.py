"""Entry point layer of petrichor: composition root, the outermost onion layer."""

from petrichor.services import health


def main() -> int:
    """Run the service entry point; returns the process exit code."""
    return health.status_code()


if __name__ == "__main__":
    raise SystemExit(main())

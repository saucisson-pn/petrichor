"""Health service: the smallest slice proving the onion wiring (RB-02)."""


def status_code() -> int:
    """Return the process exit code of a healthy service: 0."""
    return 0

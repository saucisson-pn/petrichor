"""Health service: the smallest slice proving the onion wiring (RB-02)."""

from typing import Literal

HealthStatus = Literal["ok"]
"""The closed set of health statuses crossing the HTTP boundary."""


def status() -> HealthStatus:
    """Return the health status of a healthy service."""
    return "ok"


def status_code() -> int:
    """Return the process exit code of a healthy service: 0."""
    return 0

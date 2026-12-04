"""Smoke test of the onion wiring (RB-02)."""

from petrichor.services import health


def test_status_code_is_zero() -> None:
    """A healthy service exits 0."""
    assert health.status_code() == 0

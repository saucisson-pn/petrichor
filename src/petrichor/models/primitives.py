"""Cross-cutting domain primitives (RB-07): distinct types at boundaries."""

from typing import NewType

DatabaseUrl = NewType("DatabaseUrl", str)
"""A validated database connection URL (scheme checked at the boundary)."""

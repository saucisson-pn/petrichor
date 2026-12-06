"""Review-verdict domain types (RB-05/RB-09): stored through the state store."""

import enum
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime


class VerdictKind(enum.Enum):
    """The closed set of review verdicts."""

    ACCEPT = "accept"
    REFUSE = "refuse"


@dataclass(frozen=True)
class ReviewVerdict:
    """One human verdict on a merged pull request's proposed daily tests."""

    pr_number: int
    kind: VerdictKind
    author: str
    proposed_tests: tuple[str, ...] = field(default_factory=tuple)
    reason: str | None = None
    verdict_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class VerdictError(Exception):
    """Typed domain error of the verdict service."""


class RefusalRequiresReasonError(VerdictError):
    """A refuse verdict without a reason is rejected."""

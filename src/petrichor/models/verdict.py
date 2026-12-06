"""Review-verdict domain types (RB-05/RB-09): stored through the state store.

Deterministic domain (B6): no clock, no randomness here - the id and the
timestamp are injected by the service layer.
"""

import enum
from dataclasses import dataclass
from typing import TYPE_CHECKING, NewType

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

PullRequestNumber = NewType("PullRequestNumber", int)
"""The pull-request identifier, a distinct domain primitive."""

AuthorName = NewType("AuthorName", str)
"""The verdict author's login, a distinct domain primitive."""

ReasonText = NewType("ReasonText", str)
"""The refusal reason, a distinct domain primitive."""


class VerdictKind(enum.Enum):
    """The closed set of review verdicts."""

    ACCEPT = "accept"
    REFUSE = "refuse"


@dataclass(frozen=True)
class ReviewVerdict:
    """One human verdict on a merged pull request's proposed daily tests."""

    verdict_id: uuid.UUID
    created_at: datetime
    pull_request_number: PullRequestNumber
    kind: VerdictKind
    author: AuthorName
    proposed_tests: tuple[str, ...] = ()
    reason: ReasonText | None = None


class VerdictError(Exception):
    """Typed domain error of the verdict service."""


class RefusalRequiresReasonError(VerdictError):
    """A refuse verdict without a reason is rejected."""

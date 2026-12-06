"""Verdict service (RB-05/RB-09): validation and orchestration over the store port."""

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import structlog

from petrichor.models.verdict import (
    AuthorName,
    PullRequestNumber,
    ReasonText,
    RefusalRequiresReasonError,
    ReviewVerdict,
    VerdictKind,
)

if TYPE_CHECKING:
    from petrichor.services.ports import ReviewVerdictStore

logger = structlog.get_logger(__name__)


def record_verdict(
    *,
    store: ReviewVerdictStore,
    pull_request_number: PullRequestNumber,
    kind: VerdictKind,
    author: AuthorName,
    proposed_tests: tuple[str, ...] = (),
    reason: ReasonText | None = None,
    verdict_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> ReviewVerdict:
    """Validate and store one verdict; a refusal requires a reason.

    The id and timestamp are injected here (deterministic domain, B6).
    """
    logger.debug(
        "verdict.validation.start", pull_request_number=pull_request_number, kind=kind.value
    )
    if kind is VerdictKind.REFUSE and not (reason and reason.strip()):
        logger.debug(
            "verdict.validation.rejected",
            pull_request_number=pull_request_number,
            cause="missing_reason",
        )
        raise RefusalRequiresReasonError(
            f"a refuse verdict on PR #{pull_request_number} requires a reason"
        )
    verdict = ReviewVerdict(
        verdict_id=verdict_id if verdict_id is not None else uuid.uuid4(),
        created_at=now if now is not None else datetime.now(UTC),
        pull_request_number=pull_request_number,
        kind=kind,
        author=author,
        proposed_tests=proposed_tests,
        reason=reason,
    )
    stored = store.save_verdict(verdict=verdict)
    logger.debug(
        "verdict.stored", verdict_id=str(stored.verdict_id), pull_request_number=pull_request_number
    )
    return stored

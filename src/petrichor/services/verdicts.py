"""Verdict service (RB-05/RB-09): validation and orchestration over the store port."""

from typing import TYPE_CHECKING

from petrichor.models.verdict import RefusalRequiresReasonError, ReviewVerdict, VerdictKind

if TYPE_CHECKING:
    from petrichor.services.ports import ReviewVerdictStore


def record_verdict(
    *,
    store: ReviewVerdictStore,
    pr_number: int,
    kind: VerdictKind,
    author: str,
    proposed_tests: tuple[str, ...] = (),
    reason: str | None = None,
) -> ReviewVerdict:
    """Validate and store one verdict; a refusal requires a reason."""
    if kind is VerdictKind.REFUSE and not (reason and reason.strip()):
        raise RefusalRequiresReasonError(f"a refuse verdict on PR #{pr_number} requires a reason")
    verdict = ReviewVerdict(
        pr_number=pr_number,
        kind=kind,
        author=author,
        proposed_tests=proposed_tests,
        reason=reason,
    )
    return store.save_verdict(verdict=verdict)

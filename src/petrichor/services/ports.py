"""Store ports (RB-05): the state-store contract, implemented per backend."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from petrichor.models.verdict import PullRequestNumber, ReviewVerdict


class ReviewVerdictStore(Protocol):
    """The durable contract for review verdicts (in-memory now, PostgreSQL in RB-07)."""

    def save_verdict(self, *, verdict: ReviewVerdict) -> ReviewVerdict:
        """Store one verdict."""

    def list_verdicts(
        self, *, pull_request_number: PullRequestNumber | None = None
    ) -> tuple[ReviewVerdict, ...]:
        """List verdicts, optionally filtered by pull request number."""

    def get_verdict(self, *, verdict_id: uuid.UUID) -> ReviewVerdict | None:
        """Fetch one verdict by id, or None."""

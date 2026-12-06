"""In-memory implementation of the state-store contract (RB-05)."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid

    from petrichor.models.verdict import PullRequestNumber, ReviewVerdict
    from petrichor.services.ports import ReviewVerdictStore


class InMemoryStore:
    """Default store for local dev and tests; not durable."""

    def __init__(self) -> None:
        """Initialize the empty in-memory store."""
        self._verdicts: dict[uuid.UUID, ReviewVerdict] = {}

    def save_verdict(self, *, verdict: ReviewVerdict) -> ReviewVerdict:
        """Store a verdict keyed by its id."""
        self._verdicts[verdict.verdict_id] = verdict
        return verdict

    def list_verdicts(
        self, *, pull_request_number: PullRequestNumber | None = None
    ) -> tuple[ReviewVerdict, ...]:
        """List verdicts, optionally filtered by pull request number, oldest first."""
        verdicts = sorted(self._verdicts.values(), key=lambda item: item.created_at)
        if pull_request_number is None:
            return tuple(verdicts)
        return tuple(item for item in verdicts if item.pull_request_number == pull_request_number)

    def get_verdict(self, *, verdict_id: uuid.UUID) -> ReviewVerdict | None:
        """Fetch one verdict by id, or None."""
        return self._verdicts.get(verdict_id)


def create_in_memory_store() -> ReviewVerdictStore:
    """Build the default in-memory store."""
    return InMemoryStore()

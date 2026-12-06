"""Verdict service tests (RB-05/RB-09): validation rules over the store port."""

import uuid
from datetime import UTC, datetime

import pytest
from structlog.testing import capture_logs

from petrichor.infrastructure.store.memory import create_in_memory_store
from petrichor.models.verdict import (
    AuthorName,
    PullRequestNumber,
    ReasonText,
    RefusalRequiresReasonError,
    VerdictKind,
)
from petrichor.services.verdicts import record_verdict

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)
VERDICT_ID = uuid.UUID("12345678-1234-5678-1234-567812345678")


def test_accept_verdict_is_stored_with_injected_id_and_clock() -> None:
    """An accept verdict is recorded with the injected id and timestamp."""
    store = create_in_memory_store()
    verdict = record_verdict(
        store=store,
        pull_request_number=PullRequestNumber(42),
        kind=VerdictKind.ACCEPT,
        author=AuthorName("alban"),
        proposed_tests=("deploy smoke on daily",),
        verdict_id=VERDICT_ID,
        now=NOW,
    )
    assert verdict.verdict_id == VERDICT_ID
    assert verdict.created_at == NOW
    assert store.get_verdict(verdict_id=VERDICT_ID) == verdict


@pytest.mark.parametrize("blank_reason", [None, ReasonText(""), ReasonText("   ")])
def test_refuse_with_blank_reason_is_rejected(blank_reason: ReasonText | None) -> None:
    """A refusal with an omitted, empty or whitespace-only reason raises the typed error."""
    store = create_in_memory_store()
    with capture_logs() as logs, pytest.raises(RefusalRequiresReasonError):
        record_verdict(
            store=store,
            pull_request_number=PullRequestNumber(42),
            kind=VerdictKind.REFUSE,
            author=AuthorName("alban"),
            reason=blank_reason,
            verdict_id=VERDICT_ID,
            now=NOW,
        )
    assert any(
        event["event"] == "verdict.validation.rejected" and event["cause"] == "missing_reason"
        for event in logs
    )


def test_refuse_with_reason_is_stored_and_narrated() -> None:
    """A refusal carrying a reason is recorded; the DEBUG narration is pinned."""
    store = create_in_memory_store()
    with capture_logs() as logs:
        verdict = record_verdict(
            store=store,
            pull_request_number=PullRequestNumber(42),
            kind=VerdictKind.REFUSE,
            author=AuthorName("alban"),
            reason=ReasonText("red on main"),
            verdict_id=VERDICT_ID,
            now=NOW,
        )
    assert verdict.reason == "red on main"
    events = [event["event"] for event in logs]
    assert "verdict.validation.start" in events
    assert "verdict.stored" in events

"""Verdict service tests (RB-05/RB-09): validation rules over the store port."""

import pytest

from petrichor.infrastructure.store.memory import create_in_memory_store
from petrichor.models.verdict import RefusalRequiresReasonError, VerdictKind
from petrichor.services.verdicts import record_verdict


def test_accept_verdict_is_stored() -> None:
    """An accept verdict with proposed tests is recorded."""
    store = create_in_memory_store()
    verdict = record_verdict(
        store=store,
        pr_number=42,
        kind=VerdictKind.ACCEPT,
        author="alban",
        proposed_tests=("deploy smoke on daily",),
    )
    assert store.get_verdict(verdict_id=str(verdict.verdict_id)) == verdict
    assert verdict.proposed_tests == ("deploy smoke on daily",)


def test_refuse_without_reason_is_rejected() -> None:
    """A refusal without a reason raises the typed domain error."""
    store = create_in_memory_store()
    with pytest.raises(RefusalRequiresReasonError):
        record_verdict(store=store, pr_number=42, kind=VerdictKind.REFUSE, author="alban")


def test_refuse_with_reason_is_stored() -> None:
    """A refusal carrying a reason is recorded."""
    store = create_in_memory_store()
    verdict = record_verdict(
        store=store, pr_number=42, kind=VerdictKind.REFUSE, author="alban", reason="red on main"
    )
    assert verdict.reason == "red on main"

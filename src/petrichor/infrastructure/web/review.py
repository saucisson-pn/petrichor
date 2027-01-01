"""Review-verdict HTTP endpoints (RB-09/RB-22): record and read verdicts."""

from typing import TYPE_CHECKING, Annotated

from annotated_types import Gt, MinLen
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from petrichor.models.verdict import (
    AuthorName,
    PullRequestNumber,
    ReasonText,
    RefusalRequiresReasonError,
    ReviewVerdict,
    VerdictKind,
)
from petrichor.services.verdicts import record_verdict

DEFAULT_PAGE = 50
MAX_PAGE = 200


class ProblemJsonError(HTTPException):
    """An RFC 7807 problem+json error (handler registered on the app)."""

    def __init__(
        self,
        *,
        status_code: int,
        detail: str,
        title: str = "Invalid request",
        reason: str | None = None,
    ) -> None:
        """Carry the status, detail, title and optional reason slug."""
        super().__init__(status_code=status_code, detail=detail)
        self.title = title
        self.reason = reason


if TYPE_CHECKING:
    from collections.abc import Sequence

    from fastapi import params

    from petrichor.services.ports import ReviewVerdictStore


class VerdictIn(BaseModel):
    """The write model of a review verdict."""

    pull_request_number: Annotated[int, Gt(0)]
    kind: VerdictKind
    author: Annotated[str, MinLen(1)]
    proposed_tests: tuple[str, ...] = ()
    reason: str | None = None


class VerdictOut(BaseModel):
    """The read model of a stored review verdict."""

    verdict_id: str
    created_at: str
    pull_request_number: int
    kind: VerdictKind
    author: str
    proposed_tests: tuple[str, ...]
    reason: str | None


def _to_out(verdict: ReviewVerdict) -> VerdictOut:
    """Map the domain record to the read model."""
    return VerdictOut(
        verdict_id=str(verdict.verdict_id),
        created_at=verdict.created_at.isoformat(),
        pull_request_number=int(verdict.pull_request_number),
        kind=verdict.kind,
        author=str(verdict.author),
        proposed_tests=verdict.proposed_tests,
        reason=str(verdict.reason) if verdict.reason is not None else None,
    )


def register_review_routes(
    router_target: APIRouter,
    *,
    store: ReviewVerdictStore,
    dependencies: Sequence[params.Depends] | None = None,
) -> None:
    """Attach the review endpoints to the API router with the given store."""

    @router_target.post("/review/verdicts", status_code=201, dependencies=list(dependencies or []))
    def post_verdict(payload: VerdictIn) -> VerdictOut:
        """Record one verdict; a refusal requires a reason (problem+json on 422)."""
        try:
            verdict = record_verdict(
                store=store,
                pull_request_number=PullRequestNumber(payload.pull_request_number),
                kind=payload.kind,
                author=AuthorName(payload.author),
                proposed_tests=payload.proposed_tests,
                reason=ReasonText(payload.reason) if payload.reason is not None else None,
            )
        except RefusalRequiresReasonError as error:
            raise ProblemJsonError(
                status_code=422, detail=str(error), title="Invalid verdict"
            ) from error
        return _to_out(verdict)

    @router_target.get("/review/verdicts", dependencies=list(dependencies or []))
    def get_verdicts(
        pull_request_number: Annotated[int | None, Query(gt=0)] = None,
        limit: Annotated[int, Query(gt=0, le=MAX_PAGE)] = DEFAULT_PAGE,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[VerdictOut]:
        """List verdicts (paginated, agent-readable), optionally filtered by PR number."""
        number = PullRequestNumber(pull_request_number) if pull_request_number is not None else None
        verdicts = store.list_verdicts(pull_request_number=number)
        return [_to_out(verdict) for verdict in verdicts[offset : offset + limit]]

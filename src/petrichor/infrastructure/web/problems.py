"""Typed problem+json errors (RB-17, spec §5, RFC 7807).

Every error of the API is one typed `ProblemPayload` record, serialized
with a stable shape: ``type`` is the problem base URL plus a reason slug,
``title`` is the HTTP status phrase, and ``extensions`` always carries the
reason, so a client may branch on it. The reason slugs form a closed set:
they are stable API surface, not free-form text.

The anti-polymorphism rejection of spec §12.1 renders as reason
``pattern_not_in_family`` (422), never reinterpreted; a body that does not
validate against its request model renders as ``invalid_body``; a refusal
without a reason renders as ``refusal_reason_required`` (RB-09).
"""

from __future__ import annotations

import json
from http import HTTPStatus
from typing import ClassVar

from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from petrichor.models.checks import OutOfFamilyError

PROBLEM_TYPE_BASE_URL = "https://petrichor.linard.fr/problems/"
"""The base URL of every problem type URI (spec §5, RFC 7807)."""

CONTENT_TYPE_PROBLEM_JSON = "application/problem+json"
"""The media type of every error response (spec §5)."""

REASON_PATTERN_NOT_IN_FAMILY = "pattern_not_in_family"
"""The anti-polymorphism rejection of spec §12.1: 422, never reinterpreted."""

REASON_INVALID_BODY = "invalid_body"
"""A body that does not validate against its request model: 422."""

REASON_REFUSAL_REASON_REQUIRED = "refusal_reason_required"
"""A refusal without a reason is rejected (RB-09): 422."""


class ProblemPayload(BaseModel):
    """One RFC 7807 problem+json document: the typed error record.

    A record instead of a growing parameter list: every error of the API is
    one of these, serialized with a stable shape. The reason is a slug from
    the closed set, so the type URI is stable API surface.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    _REASONS: ClassVar[frozenset[str]] = frozenset(
        {
            REASON_PATTERN_NOT_IN_FAMILY,
            REASON_INVALID_BODY,
            REASON_REFUSAL_REASON_REQUIRED,
        }
    )
    """The closed set of reason slugs (spec §5: stable API surface)."""

    status: HTTPStatus
    reason: str = Field(min_length=1)
    detail: str = Field(min_length=1)
    instance: str = ""
    extensions: dict[str, float | int] = Field(default_factory=dict)

    @field_validator("reason")
    @classmethod
    def reason_is_a_known_slug(cls, value: str) -> str:
        """Reject an unknown reason slug: the set is closed, the API is typed."""
        if value not in cls._REASONS:
            raise ValueError(f"Unknown problem reason {value!r}: the reason set is closed.")
        return value

    def document(self) -> dict[str, object]:
        """The RFC 7807 JSON object with a stable shape."""
        return {
            "type": f"{PROBLEM_TYPE_BASE_URL}{self.reason}",
            "title": self.status.phrase,
            "status": self.status.value,
            "detail": self.detail,
            "instance": self.instance,
            "extensions": {"reason": self.reason, **self.extensions},
        }

    def body(self) -> bytes:
        """The serialized problem document (sorted keys, compact separators)."""
        return json.dumps(self.document(), sort_keys=True, separators=(",", ":")).encode("utf-8")


def problem(*, status: HTTPStatus, reason: str, detail: str) -> ProblemPayload:
    """Build one problem payload; the instance is filled at response time."""
    return ProblemPayload(status=status, reason=reason, detail=detail)


def _carries_out_of_family(details: object) -> bool:
    """Whether one pydantic error detail carries the typed out-of-family signal."""
    if not isinstance(details, list):
        return False
    for detail in details:
        if not isinstance(detail, dict):
            continue
        ctx = detail.get("ctx")
        if isinstance(ctx, dict) and isinstance(ctx.get("error"), OutOfFamilyError):
            return True
    return False


def problem_from_check_validation(*, error: ValidationError) -> ProblemPayload:
    """Map a check-question validation error to its typed problem (spec §12.1).

    The out-of-family rejection is detected through its typed signal
    (`OutOfFamilyError` carried in the error context), never by matching
    the message text; every other validation failure of a check question is
    an invalid body. Both render as 422 problem+json.
    """
    status = HTTPStatus.UNPROCESSABLE_ENTITY
    if _carries_out_of_family(error.errors()):
        return problem(status=status, reason=REASON_PATTERN_NOT_IN_FAMILY, detail=str(error))
    return problem(status=status, reason=REASON_INVALID_BODY, detail=str(error))


def problem_from_request_validation(*, errors: object) -> ProblemPayload:
    """Map request-validation error details to the typed invalid-body problem."""
    details = errors if isinstance(errors, list) else []
    messages = [str(item.get("msg")) for item in details if isinstance(item, dict)]
    detail = "; ".join(messages) if messages else "the request body is invalid"
    return problem(
        status=HTTPStatus.UNPROCESSABLE_ENTITY, reason=REASON_INVALID_BODY, detail=detail
    )


def problem_response(*, payload: ProblemPayload) -> JSONResponse:
    """Render one problem payload as an RFC 7807 problem+json response."""
    return JSONResponse(
        status_code=payload.status.value,
        content=payload.document(),
        media_type=CONTENT_TYPE_PROBLEM_JSON,
    )

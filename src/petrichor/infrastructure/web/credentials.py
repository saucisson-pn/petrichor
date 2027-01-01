"""HTTP credentials dependency (RB-20): wires CredentialsService into FastAPI."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import structlog
from fastapi import Request  # noqa: TC002 - FastAPI resolves the annotation at runtime

from petrichor.infrastructure.web.review import ProblemJsonError
from petrichor.models.auth import SESSION_COOKIE, Principal, UnauthorizedError

if TYPE_CHECKING:
    from collections.abc import Callable

    from petrichor.services.credentials import CredentialsService

logger = structlog.get_logger(__name__)

AUTHORIZATION_HEADER = "authorization"


def make_require_principal(
    credentials: CredentialsService,
) -> Callable[[Request], Principal]:
    """Build the FastAPI dependency that authenticates every protected request."""

    def require_principal(request: Request) -> Principal:
        """Resolve the principal from the session cookie or the Bearer credential."""
        try:
            principal = credentials.authenticate(
                session_cookie=request.cookies.get(SESSION_COOKIE),
                authorization=request.headers.get(AUTHORIZATION_HEADER),
                now=datetime.now(UTC),
            )
        except UnauthorizedError as error:
            logger.debug("api_request.unauthorized", reason=error.reason)
            raise ProblemJsonError(
                status_code=401,
                detail=str(error),
                title="Unauthorized",
                reason=error.reason,
            ) from error
        logger.debug("api_request.authorized", subject=principal.subject, via=principal.via.value)
        return principal

    return require_principal

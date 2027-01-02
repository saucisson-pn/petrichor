"""Create the sessions table (RB-19 server-side sessions)."""

from collections.abc import Sequence  # noqa: TC003 - runtime annotations

import sqlalchemy as sa
import structlog
from alembic import op

from petrichor.infrastructure.store.migration_schema import (
    validate_existing_session_schema,
)
from petrichor.models.auth import SESSION_ID_LENGTH, SUBJECT_LENGTH
from petrichor.models.migrations import (
    CREATED_AT_COLUMN,
    EXPIRES_AT_COLUMN,
    ID_TOKEN_COLUMN,
    SESSION_ID_COLUMN,
    SESSIONS_TABLE_NAME,
    SUBJECT_COLUMN,
)

revision: str = "0002_create_sessions"
down_revision: str | None = "0001_create_review_verdicts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = structlog.get_logger(__name__)


def upgrade() -> None:
    """Create the sessions table without replacing data or accepting drift."""
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(SESSIONS_TABLE_NAME):
        validate_existing_session_schema(inspector=inspector)
        logger.debug("migration.sessions.exists")
        return
    op.create_table(
        SESSIONS_TABLE_NAME,
        sa.Column(
            name=SESSION_ID_COLUMN,
            type_=sa.String(SESSION_ID_LENGTH),
            primary_key=True,
        ),
        sa.Column(name=SUBJECT_COLUMN, type_=sa.String(SUBJECT_LENGTH), nullable=False),
        sa.Column(name=CREATED_AT_COLUMN, type_=sa.DateTime(timezone=True), nullable=False),
        sa.Column(name=EXPIRES_AT_COLUMN, type_=sa.DateTime(timezone=True), nullable=False),
        sa.Column(name=ID_TOKEN_COLUMN, type_=sa.Text(), nullable=False),
    )
    logger.debug("migration.sessions.created")


def downgrade() -> None:
    """Migrations are forward-only (F3)."""
    raise NotImplementedError("migrations are forward-only (F3)")

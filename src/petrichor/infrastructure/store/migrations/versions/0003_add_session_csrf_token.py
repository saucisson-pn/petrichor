"""Add the nullable session-bound CSRF token column (RB-19, expand phase).

Existing sessions remain stored with a NULL token and are rejected at read
time, which invalidates them without destroying data or breaking old writers.
A later contract migration can remove those invalid rows and enforce NOT NULL
after every deployed writer has moved to the token-bearing shape (F4).
"""

from collections.abc import Sequence  # noqa: TC003 - runtime annotations

import sqlalchemy as sa
import structlog
from alembic import op

from petrichor.infrastructure.store.migration_schema import reject_migration_schema
from petrichor.models.auth import CSRF_TOKEN_LENGTH
from petrichor.models.migrations import CSRF_TOKEN_COLUMN, SESSIONS_TABLE_NAME

revision: str = "0003_add_session_csrf_token"
down_revision: str | None = "0002_create_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CSRF_SCHEMA_EVENT = "migration.session_csrf.rejected"
CSRF_EXISTS_EVENT = "migration.session_csrf.exists"
CSRF_ADDED_EVENT = "migration.session_csrf.added"

logger = structlog.get_logger(__name__)


def upgrade() -> None:
    """Add the nullable CSRF column; a no-op when it already exists (F3/F4)."""
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(SESSIONS_TABLE_NAME):
        reject_migration_schema(
            event=CSRF_SCHEMA_EVENT,
            detail="sessions table must exist before the CSRF expansion",
        )
    existing = {column["name"]: column for column in inspector.get_columns(SESSIONS_TABLE_NAME)}
    if CSRF_TOKEN_COLUMN in existing:
        column = existing[CSRF_TOKEN_COLUMN]
        column_type = column["type"]
        if (
            not isinstance(column_type, sa.String)
            or column_type.length != CSRF_TOKEN_LENGTH
            or column["nullable"] is not True
        ):
            reject_migration_schema(
                event=CSRF_SCHEMA_EVENT,
                detail=(
                    f"{CSRF_TOKEN_COLUMN} must be nullable String({CSRF_TOKEN_LENGTH}); "
                    f"got type={column_type!r}, nullable={column['nullable']!r}"
                ),
            )
        logger.debug(CSRF_EXISTS_EVENT)
        return
    with op.batch_alter_table(SESSIONS_TABLE_NAME) as batch_op:
        batch_op.add_column(
            sa.Column(
                name=CSRF_TOKEN_COLUMN,
                type_=sa.String(CSRF_TOKEN_LENGTH),
                nullable=True,
            )
        )
    logger.debug(CSRF_ADDED_EVENT)


def downgrade() -> None:
    """Migrations are forward-only (F3)."""
    raise NotImplementedError("migrations are forward-only (F3)")

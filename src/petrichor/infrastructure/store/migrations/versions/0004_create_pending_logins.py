"""Create durable, single-use OIDC authorization transactions (RB-19)."""

from collections.abc import Sequence  # noqa: TC003 - runtime annotations

import sqlalchemy as sa
import structlog
from alembic import op

from petrichor.infrastructure.store.migration_schema import (
    PENDING_LOGIN_EXPIRY_CHECK,
    PENDING_LOGIN_EXPIRY_INDEX,
    validate_existing_pending_login_schema,
)
from petrichor.models.auth import (
    BROWSER_BINDING_HASH_LENGTH,
    NONCE_LENGTH,
    PKCE_VERIFIER_LENGTH,
    STATE_HASH_LENGTH,
)
from petrichor.models.migrations import (
    BROWSER_BINDING_HASH_COLUMN,
    CODE_VERIFIER_COLUMN,
    CREATED_AT_COLUMN,
    EXPIRES_AT_COLUMN,
    NONCE_COLUMN,
    PENDING_LOGINS_TABLE_NAME,
    RETURN_TO_COLUMN,
    STATE_HASH_COLUMN,
)

revision: str = "0004_create_pending_logins"
down_revision: str | None = "0003_add_session_csrf_token"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = structlog.get_logger(__name__)


def upgrade() -> None:
    """Create the pending-login table without replacing data or accepting drift."""
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(PENDING_LOGINS_TABLE_NAME):
        validate_existing_pending_login_schema(inspector=inspector)
        logger.debug("migration.pending_logins.exists")
        return
    op.create_table(
        PENDING_LOGINS_TABLE_NAME,
        sa.Column(
            name=STATE_HASH_COLUMN,
            type_=sa.String(STATE_HASH_LENGTH),
            primary_key=True,
        ),
        sa.Column(
            name=BROWSER_BINDING_HASH_COLUMN,
            type_=sa.String(BROWSER_BINDING_HASH_LENGTH),
            nullable=False,
        ),
        sa.Column(name=NONCE_COLUMN, type_=sa.String(NONCE_LENGTH), nullable=False),
        sa.Column(
            name=CODE_VERIFIER_COLUMN,
            type_=sa.String(PKCE_VERIFIER_LENGTH),
            nullable=False,
        ),
        sa.Column(name=RETURN_TO_COLUMN, type_=sa.Text(), nullable=False),
        sa.Column(name=CREATED_AT_COLUMN, type_=sa.DateTime(timezone=True), nullable=False),
        sa.Column(name=EXPIRES_AT_COLUMN, type_=sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            f"{EXPIRES_AT_COLUMN} > {CREATED_AT_COLUMN}",
            name=PENDING_LOGIN_EXPIRY_CHECK,
        ),
    )
    op.create_index(
        index_name=PENDING_LOGIN_EXPIRY_INDEX,
        table_name=PENDING_LOGINS_TABLE_NAME,
        columns=[EXPIRES_AT_COLUMN],
    )
    logger.debug("migration.pending_logins.created")


def downgrade() -> None:
    """Migrations are forward-only (F3)."""
    raise NotImplementedError("migrations are forward-only (F3)")

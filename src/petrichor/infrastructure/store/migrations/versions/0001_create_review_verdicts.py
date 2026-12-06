"""Create the review_verdicts table (RB-05 initial schema)."""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0001_create_review_verdicts"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the review verdict table."""
    op.create_table(
        "review_verdicts",
        sa.Column("verdict_id", sa.dialects.postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("pull_request_number", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Enum("accept", "refuse", name="verdict_kind"), nullable=False),
        sa.Column("author", sa.String(255), nullable=False),
        sa.Column("proposed_tests", sa.Text(), nullable=False, server_default=""),
        sa.Column("reason", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_review_verdicts_pull_request_number", "review_verdicts", ["pull_request_number"]
    )


def downgrade() -> None:
    """Migrations are forward-only (F3): restore from backup, then fix forward."""
    raise NotImplementedError("migrations are forward-only (F3)")

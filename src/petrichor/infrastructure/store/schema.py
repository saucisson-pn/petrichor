"""SQLAlchemy schema of the state store (RB-05): the migrations' target metadata."""

from sqlalchemy import Column, DateTime, Enum, Integer, MetaData, String, Table, Text
from sqlalchemy.dialects.postgresql import UUID

metadata = MetaData()

review_verdicts = Table(
    "review_verdicts",
    metadata,
    Column("verdict_id", UUID(as_uuid=True), primary_key=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("pull_request_number", Integer, nullable=False, index=True),
    Column("kind", Enum("accept", "refuse", name="verdict_kind"), nullable=False),
    Column("author", String(255), nullable=False),
    Column("proposed_tests", Text, nullable=False, server_default=""),
    Column("reason", Text, nullable=True),
)

sessions = Table(
    "sessions",
    metadata,
    Column("session_id", String(64), primary_key=True),
    Column("subject", String(255), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("id_token", Text, nullable=False),
)

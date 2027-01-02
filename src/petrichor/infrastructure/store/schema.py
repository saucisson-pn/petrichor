"""SQLAlchemy schema of the state store (RB-05): the migrations' target metadata."""

from sqlalchemy import Column, DateTime, Enum, Integer, MetaData, String, Table, Text
from sqlalchemy.dialects.postgresql import UUID

from petrichor.models.auth import CSRF_TOKEN_LENGTH, SESSION_ID_LENGTH, SUBJECT_LENGTH
from petrichor.models.migrations import (
    CREATED_AT_COLUMN,
    CSRF_TOKEN_COLUMN,
    EXPIRES_AT_COLUMN,
    ID_TOKEN_COLUMN,
    SESSION_ID_COLUMN,
    SESSIONS_TABLE_NAME,
    SUBJECT_COLUMN,
)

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
    SESSIONS_TABLE_NAME,
    metadata,
    Column(name=SESSION_ID_COLUMN, type_=String(SESSION_ID_LENGTH), primary_key=True),
    Column(name=SUBJECT_COLUMN, type_=String(SUBJECT_LENGTH), nullable=False),
    Column(name=CREATED_AT_COLUMN, type_=DateTime(timezone=True), nullable=False),
    Column(name=EXPIRES_AT_COLUMN, type_=DateTime(timezone=True), nullable=False),
    Column(name=ID_TOKEN_COLUMN, type_=Text, nullable=False),
    Column(name=CSRF_TOKEN_COLUMN, type_=String(CSRF_TOKEN_LENGTH), nullable=True),
)

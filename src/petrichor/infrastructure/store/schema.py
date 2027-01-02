"""SQLAlchemy schema of the state store (RB-05): the migrations' target metadata."""

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID

from petrichor.infrastructure.store.migration_schema import (
    PENDING_LOGIN_EXPIRY_CHECK,
    PENDING_LOGIN_EXPIRY_INDEX,
)
from petrichor.models.auth import (
    BROWSER_BINDING_HASH_LENGTH,
    CSRF_TOKEN_LENGTH,
    NONCE_LENGTH,
    PKCE_VERIFIER_LENGTH,
    SESSION_ID_LENGTH,
    STATE_HASH_LENGTH,
    SUBJECT_LENGTH,
)
from petrichor.models.migrations import (
    BROWSER_BINDING_HASH_COLUMN,
    CODE_VERIFIER_COLUMN,
    CREATED_AT_COLUMN,
    CSRF_TOKEN_COLUMN,
    EXPIRES_AT_COLUMN,
    ID_TOKEN_COLUMN,
    NONCE_COLUMN,
    PENDING_LOGINS_TABLE_NAME,
    RETURN_TO_COLUMN,
    SESSION_ID_COLUMN,
    SESSIONS_TABLE_NAME,
    STATE_HASH_COLUMN,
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

pending_logins = Table(
    PENDING_LOGINS_TABLE_NAME,
    metadata,
    Column(
        name=STATE_HASH_COLUMN,
        type_=String(STATE_HASH_LENGTH),
        primary_key=True,
    ),
    Column(
        name=BROWSER_BINDING_HASH_COLUMN,
        type_=String(BROWSER_BINDING_HASH_LENGTH),
        nullable=False,
    ),
    Column(name=NONCE_COLUMN, type_=String(NONCE_LENGTH), nullable=False),
    Column(
        name=CODE_VERIFIER_COLUMN,
        type_=String(PKCE_VERIFIER_LENGTH),
        nullable=False,
    ),
    Column(name=RETURN_TO_COLUMN, type_=Text, nullable=False),
    Column(name=CREATED_AT_COLUMN, type_=DateTime(timezone=True), nullable=False),
    Column(name=EXPIRES_AT_COLUMN, type_=DateTime(timezone=True), nullable=False),
    CheckConstraint(
        f"{EXPIRES_AT_COLUMN} > {CREATED_AT_COLUMN}",
        name=PENDING_LOGIN_EXPIRY_CHECK,
    ),
)
Index(PENDING_LOGIN_EXPIRY_INDEX, pending_logins.c.expires_at)

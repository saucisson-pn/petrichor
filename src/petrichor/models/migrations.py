"""Persistent migration contracts shared by the domain and its adapters."""

SESSIONS_TABLE_NAME = "sessions"
"""The sessions table name shared by migrations and runtime metadata."""

SESSION_ID_COLUMN = "session_id"
SUBJECT_COLUMN = "subject"
CREATED_AT_COLUMN = "created_at"
EXPIRES_AT_COLUMN = "expires_at"
ID_TOKEN_COLUMN = "id_token"  # noqa: S105 - column name, not a secret
CSRF_TOKEN_COLUMN = "csrf_token"  # noqa: S105 - column name, not a secret

PENDING_LOGINS_TABLE_NAME = "pending_logins"
STATE_HASH_COLUMN = "state_hash"
BROWSER_BINDING_HASH_COLUMN = "browser_binding_hash"
NONCE_COLUMN = "nonce"
CODE_VERIFIER_COLUMN = "code_verifier"
RETURN_TO_COLUMN = "return_to"
POSTGRES_PRIMARY_KEY_SUFFIX = "_pkey"
"""Table/column names and the PostgreSQL default primary-key constraint suffix."""


class MigrationSchemaError(Exception):
    """A migration precondition or an existing schema violates its contract."""

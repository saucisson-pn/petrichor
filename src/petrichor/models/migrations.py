"""Persistent migration contracts shared by the domain and its adapters."""

SESSION_ID_COLUMN = "session_id"
SUBJECT_COLUMN = "subject"
CREATED_AT_COLUMN = "created_at"
EXPIRES_AT_COLUMN = "expires_at"
ID_TOKEN_COLUMN = "id_token"  # noqa: S105 - column name, not a secret
"""Column names shared by migrations and runtime metadata."""


class MigrationSchemaError(Exception):
    """A migration precondition or an existing schema violates its contract."""

"""Executable schema contracts shared by the authentication migrations."""

from __future__ import annotations

from typing import TYPE_CHECKING, NoReturn

import sqlalchemy as sa
import structlog

from petrichor.models.auth import SESSION_ID_LENGTH, SUBJECT_LENGTH
from petrichor.models.migrations import (
    CREATED_AT_COLUMN,
    EXPIRES_AT_COLUMN,
    ID_TOKEN_COLUMN,
    POSTGRES_PRIMARY_KEY_SUFFIX,
    SESSION_ID_COLUMN,
    SESSIONS_TABLE_NAME,
    SUBJECT_COLUMN,
    MigrationSchemaError,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

SESSION_SCHEMA_EVENT = "migration.sessions.rejected"
SESSION_SCHEMA_VALIDATED_EVENT = "migration.sessions.validated"
SQLITE_DIALECT_NAME = "sqlite"
POSTGRESQL_DIALECT_NAME = "postgresql"
SESSION_COLUMNS = frozenset(
    {
        SESSION_ID_COLUMN,
        SUBJECT_COLUMN,
        CREATED_AT_COLUMN,
        EXPIRES_AT_COLUMN,
        ID_TOKEN_COLUMN,
    }
)

logger = structlog.get_logger(__name__)


def reject_migration_schema(*, event: str, detail: str) -> NoReturn:
    """Narrate a safe schema-contract category and raise its typed error."""
    logger.warning(event, reason=detail)
    raise MigrationSchemaError(detail)


def _reflected_columns(
    *, inspector: sa.Inspector, table_name: str
) -> dict[str, Mapping[str, object]]:
    return {str(column["name"]): column for column in inspector.get_columns(table_name)}


def _validate_required_columns(
    *, columns: Mapping[str, Mapping[str, object]], required: frozenset[str], event: str
) -> None:
    missing = required - set(columns)
    if missing:
        reject_migration_schema(event=event, detail=f"missing columns: {sorted(missing)}")
    if any(columns[name]["nullable"] for name in required):
        reject_migration_schema(event=event, detail="a required column is nullable")


def _is_string_with_length(*, value: object, length: int) -> bool:
    return isinstance(value, sa.String) and value.length == length


def _is_timezone_datetime(*, value: object, dialect_name: str) -> bool:
    """SQLite reflects every DATETIME without retaining its timezone argument."""
    return isinstance(value, sa.DateTime) and (
        dialect_name == SQLITE_DIALECT_NAME or value.timezone is True
    )


def _require_string(
    *, columns: Mapping[str, Mapping[str, object]], name: str, length: int, event: str
) -> None:
    if not _is_string_with_length(value=columns[name]["type"], length=length):
        reject_migration_schema(event=event, detail=f"{name} has the wrong type or length")


def _require_timezone_datetime(
    *,
    columns: Mapping[str, Mapping[str, object]],
    name: str,
    dialect_name: str,
    event: str,
) -> None:
    if not _is_timezone_datetime(value=columns[name]["type"], dialect_name=dialect_name):
        reject_migration_schema(event=event, detail=f"{name} is not a timezone-aware datetime")


def _require_text(*, columns: Mapping[str, Mapping[str, object]], name: str, event: str) -> None:
    if not isinstance(columns[name]["type"], sa.Text):
        reject_migration_schema(event=event, detail=f"{name} is not text")


def validate_session_columns(
    *, columns: Mapping[str, Mapping[str, object]], dialect_name: str
) -> None:
    """Validate every persisted session type independently of Alembic."""
    _validate_required_columns(
        columns=columns, required=SESSION_COLUMNS, event=SESSION_SCHEMA_EVENT
    )
    _require_string(
        columns=columns,
        name=SESSION_ID_COLUMN,
        length=SESSION_ID_LENGTH,
        event=SESSION_SCHEMA_EVENT,
    )
    _require_string(
        columns=columns,
        name=SUBJECT_COLUMN,
        length=SUBJECT_LENGTH,
        event=SESSION_SCHEMA_EVENT,
    )
    _require_timezone_datetime(
        columns=columns,
        name=CREATED_AT_COLUMN,
        dialect_name=dialect_name,
        event=SESSION_SCHEMA_EVENT,
    )
    _require_timezone_datetime(
        columns=columns,
        name=EXPIRES_AT_COLUMN,
        dialect_name=dialect_name,
        event=SESSION_SCHEMA_EVENT,
    )
    _require_text(columns=columns, name=ID_TOKEN_COLUMN, event=SESSION_SCHEMA_EVENT)
    logger.debug(SESSION_SCHEMA_VALIDATED_EVENT)


def _validate_primary_key(
    *, inspector: sa.Inspector, table_name: str, column_name: str, event: str
) -> None:
    constraint = inspector.get_pk_constraint(table_name)
    if constraint["constrained_columns"] != [column_name]:
        reject_migration_schema(event=event, detail=f"{column_name} is not the sole primary key")
    expected_name = f"{table_name}{POSTGRES_PRIMARY_KEY_SUFFIX}"
    actual_name = constraint["name"]
    if inspector.bind.dialect.name == POSTGRESQL_DIALECT_NAME and actual_name != expected_name:
        reject_migration_schema(
            event=event,
            detail=(
                f"primary key constraint {actual_name!r} on {table_name} "
                f"must be named {expected_name!r}"
            ),
        )


def _validate_index_contract(
    *,
    inspector: sa.Inspector,
    table_name: str,
    primary_key_column: str,
    event: str,
) -> None:
    """Allow only the primary-key index on the sessions table."""
    for index in inspector.get_indexes(table_name):
        columns = index["column_names"]
        if index.get("unique") and columns == [primary_key_column]:
            continue
        reject_migration_schema(
            event=event,
            detail=(f"unexpected index {index['name']!r} on {table_name} with columns {columns!r}"),
        )


def validate_existing_session_schema(*, inspector: sa.Inspector) -> None:
    """Accept an existing sessions table only when its full contract matches."""
    columns = _reflected_columns(inspector=inspector, table_name=SESSIONS_TABLE_NAME)
    validate_session_columns(columns=columns, dialect_name=inspector.bind.dialect.name)
    _validate_primary_key(
        inspector=inspector,
        table_name=SESSIONS_TABLE_NAME,
        column_name=SESSION_ID_COLUMN,
        event=SESSION_SCHEMA_EVENT,
    )
    _validate_index_contract(
        inspector=inspector,
        table_name=SESSIONS_TABLE_NAME,
        primary_key_column=SESSION_ID_COLUMN,
        event=SESSION_SCHEMA_EVENT,
    )

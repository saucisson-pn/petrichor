"""Execution tests of the Alembic migrations on scratch databases."""

import re
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from structlog.testing import capture_logs

from petrichor.infrastructure.store.migration_schema import (
    POSTGRESQL_DIALECT_NAME,
    validate_session_columns,
)
from petrichor.models.auth import SESSION_ID_LENGTH, SUBJECT_LENGTH
from petrichor.models.migrations import (
    CREATED_AT_COLUMN,
    EXPIRES_AT_COLUMN,
    ID_TOKEN_COLUMN,
    SESSION_ID_COLUMN,
    SUBJECT_COLUMN,
    MigrationSchemaError,
)

INI = Path(__file__).resolve().parents[1] / "src/petrichor/infrastructure/store/alembic.ini"


def _valid_session_columns() -> dict[str, dict[str, object]]:
    return {
        SESSION_ID_COLUMN: {"type": sa.String(SESSION_ID_LENGTH), "nullable": False},
        SUBJECT_COLUMN: {"type": sa.String(SUBJECT_LENGTH), "nullable": False},
        CREATED_AT_COLUMN: {"type": sa.DateTime(timezone=True), "nullable": False},
        EXPIRES_AT_COLUMN: {"type": sa.DateTime(timezone=True), "nullable": False},
        ID_TOKEN_COLUMN: {"type": sa.Text(), "nullable": False},
    }


def test_upgrade_head_creates_review_verdicts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """alembic upgrade head creates the review_verdicts table (executes alembic+sqlalchemy)."""
    database = tmp_path / "migrations.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    config = Config(str(INI))
    command.upgrade(config, "head")
    engine = create_engine(f"sqlite:///{database}")
    assert "review_verdicts" in inspect(engine).get_table_names()
    engine.dispose()


def test_session_column_validation_accepts_the_complete_contract() -> None:
    """The direct PostgreSQL type oracle accepts and narrates the full contract."""
    with capture_logs() as logs:
        validate_session_columns(
            columns=_valid_session_columns(), dialect_name=POSTGRESQL_DIALECT_NAME
        )
    assert any(
        entry["event"] == "migration.sessions.validated" and entry["log_level"] == "debug"
        for entry in logs
    )


@pytest.mark.parametrize(
    ("column_name", "column_type", "reason"),
    [
        (SUBJECT_COLUMN, sa.String(1), "subject has the wrong type or length"),
        (
            CREATED_AT_COLUMN,
            sa.DateTime(timezone=False),
            "created_at is not a timezone-aware datetime",
        ),
        (
            EXPIRES_AT_COLUMN,
            sa.DateTime(timezone=False),
            "expires_at is not a timezone-aware datetime",
        ),
        (ID_TOKEN_COLUMN, sa.String(64), "id_token is not text"),
    ],
)
def test_session_column_validation_rejects_each_divergent_type(
    column_name: str, column_type: object, reason: str
) -> None:
    """Each session type guard has a direct failing assertion on PostgreSQL."""
    columns = _valid_session_columns()
    columns[column_name] = {"type": column_type, "nullable": False}
    with (
        capture_logs() as logs,
        pytest.raises(MigrationSchemaError, match=re.escape(reason)),
    ):
        validate_session_columns(columns=columns, dialect_name=POSTGRESQL_DIALECT_NAME)
    assert any(
        entry["event"] == "migration.sessions.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == reason
        for entry in logs
    )

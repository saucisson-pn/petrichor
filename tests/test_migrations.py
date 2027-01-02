"""Execution tests of the Alembic migrations on scratch databases."""

import re
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from structlog.testing import capture_logs

from petrichor.infrastructure.store.migration_schema import (
    POSTGRESQL_DIALECT_NAME,
    validate_existing_session_schema,
    validate_session_columns,
)
from petrichor.models.auth import CSRF_TOKEN_LENGTH, SESSION_ID_LENGTH, SUBJECT_LENGTH
from petrichor.models.migrations import (
    CREATED_AT_COLUMN,
    CSRF_TOKEN_COLUMN,
    EXPIRES_AT_COLUMN,
    ID_TOKEN_COLUMN,
    POSTGRES_PRIMARY_KEY_SUFFIX,
    SESSION_ID_COLUMN,
    SESSIONS_TABLE_NAME,
    SUBJECT_COLUMN,
    MigrationSchemaError,
)

INI = Path(__file__).resolve().parents[1] / "src/petrichor/infrastructure/store/alembic.ini"
SESSION_ROW = {
    "session_id": "session-that-must-survive",
    "subject": "alice",
    "created_at": "2026-12-06 12:00:00+00:00",
    "expires_at": "2026-12-06 20:00:00+00:00",
    "id_token": "id-token-that-must-survive",
}


def _valid_session_columns() -> dict[str, dict[str, object]]:
    return {
        SESSION_ID_COLUMN: {"type": sa.String(SESSION_ID_LENGTH), "nullable": False},
        SUBJECT_COLUMN: {"type": sa.String(SUBJECT_LENGTH), "nullable": False},
        CREATED_AT_COLUMN: {"type": sa.DateTime(timezone=True), "nullable": False},
        EXPIRES_AT_COLUMN: {"type": sa.DateTime(timezone=True), "nullable": False},
        ID_TOKEN_COLUMN: {"type": sa.Text(), "nullable": False},
    }


def _insert_legacy_session(*, database: Path) -> None:
    """Insert the pre-CSRF row shape through the old writer contract."""
    engine = create_engine(f"sqlite:///{database}")
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO sessions "
                    "(session_id, subject, created_at, expires_at, id_token) "
                    "VALUES "
                    "(:session_id, :subject, :created_at, :expires_at, :id_token)"
                ),
                SESSION_ROW,
            )
    finally:
        engine.dispose()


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


def test_upgrade_to_sessions_creates_the_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The 0002 revision executes and creates only its own schema increment."""
    database = tmp_path / "migrations.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    config = Config(str(INI))
    with capture_logs() as logs:
        command.upgrade(config, "0002_create_sessions")
    assert any(
        entry["event"] == "migration.sessions.created" and entry["log_level"] == "debug"
        for entry in logs
    )
    engine = create_engine(f"sqlite:///{database}")
    try:
        assert "review_verdicts" in inspect(engine).get_table_names()
        assert "sessions" in inspect(engine).get_table_names()
    finally:
        engine.dispose()


def test_sessions_migration_rerun_preserves_existing_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Re-running 0002 is a data-preserving no-op, not a drop and recreate."""
    database = tmp_path / "migrations.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    config = Config(str(INI))
    command.upgrade(config, "0002_create_sessions")
    _insert_legacy_session(database=database)
    engine = create_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        connection.execute(
            text("CREATE UNIQUE INDEX sessions_session_id_key ON sessions (session_id)")
        )
    engine.dispose()
    command.stamp(config, "0001_create_review_verdicts")
    with capture_logs() as logs:
        command.upgrade(config, "0002_create_sessions")
    assert any(
        entry["event"] == "migration.sessions.exists" and entry["log_level"] == "debug"
        for entry in logs
    )
    engine = create_engine(f"sqlite:///{database}")
    try:
        with engine.connect() as connection:
            row = connection.execute(
                text("SELECT session_id, subject, id_token FROM sessions")
            ).one()
        assert row == (
            SESSION_ROW["session_id"],
            SESSION_ROW["subject"],
            SESSION_ROW["id_token"],
        )
    finally:
        engine.dispose()


def test_sessions_migration_rejects_a_divergent_existing_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An existing table missing required columns fails loudly instead of passing."""
    database = tmp_path / "migrations.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    config = Config(str(INI))
    command.upgrade(config, "0001_create_review_verdicts")
    engine = create_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE sessions (session_id VARCHAR(64) PRIMARY KEY)"))
    engine.dispose()
    with capture_logs() as logs, pytest.raises(MigrationSchemaError, match="expires_at"):
        command.upgrade(config, "0002_create_sessions")
    assert any(
        entry["event"] == "migration.sessions.rejected"
        and entry["log_level"] == "warning"
        and "expires_at" in entry["reason"]
        for entry in logs
    )


@pytest.mark.parametrize(
    ("table_sql", "reason"),
    [
        (
            "CREATE TABLE sessions ("
            "session_id VARCHAR(1) NOT NULL PRIMARY KEY, "
            "subject VARCHAR(255) NOT NULL, "
            "created_at DATETIME NOT NULL, "
            "expires_at DATETIME NOT NULL, "
            "id_token TEXT NOT NULL)",
            "session_id has the wrong type or length",
        ),
        (
            "CREATE TABLE sessions ("
            "session_id VARCHAR(64) PRIMARY KEY, "
            "subject VARCHAR(255) NOT NULL, "
            "created_at DATETIME NOT NULL, "
            "expires_at DATETIME NOT NULL, "
            "id_token TEXT NULL)",
            "a required column is nullable",
        ),
        (
            "CREATE TABLE sessions ("
            "session_id VARCHAR(64) NOT NULL, "
            "subject VARCHAR(255) NOT NULL, "
            "created_at DATETIME NOT NULL, "
            "expires_at DATETIME NOT NULL, "
            "id_token TEXT NOT NULL)",
            "session_id is not the sole primary key",
        ),
    ],
)
def test_sessions_migration_rejects_invalid_existing_constraints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    table_sql: str,
    reason: str,
) -> None:
    """Wrong lengths, nullable columns, and a missing primary key fail closed."""
    database = tmp_path / "migrations.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    config = Config(str(INI))
    command.upgrade(config, "0001_create_review_verdicts")
    engine = create_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        connection.execute(text(table_sql))
    engine.dispose()
    with capture_logs() as logs, pytest.raises(MigrationSchemaError, match=reason):
        command.upgrade(config, "0002_create_sessions")
    assert any(
        entry["event"] == "migration.sessions.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == reason
        for entry in logs
    )


def test_sessions_migration_rejects_an_unexpected_unique_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second unique constraint cannot be mistaken for the session primary key."""
    database = tmp_path / "sessions-unexpected-index.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    config = Config(str(INI))
    command.upgrade(config, "0001_create_review_verdicts")
    engine = create_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE sessions ("
                "session_id VARCHAR(64) NOT NULL PRIMARY KEY, "
                "subject VARCHAR(255) NOT NULL, "
                "created_at DATETIME NOT NULL, "
                "expires_at DATETIME NOT NULL, "
                "id_token TEXT NOT NULL)"
            )
        )
        connection.execute(text("CREATE UNIQUE INDEX sessions_subject_key ON sessions (subject)"))
    engine.dispose()
    reason = "unexpected index 'sessions_subject_key' on sessions with columns ['subject']"
    with (
        capture_logs() as logs,
        pytest.raises(MigrationSchemaError, match=re.escape(reason)),
    ):
        command.upgrade(config, "0002_create_sessions")
    assert any(
        entry["event"] == "migration.sessions.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == reason
        for entry in logs
    )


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


def test_session_schema_validation_rejects_a_wrong_postgresql_primary_key_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The public schema guard reports the actual and expected PostgreSQL key names."""
    engine = create_engine("sqlite://")
    inspector = inspect(engine)
    monkeypatch.setattr(inspector.bind.dialect, "name", POSTGRESQL_DIALECT_NAME)
    monkeypatch.setattr(
        inspector,
        "get_columns",
        lambda _table_name: [
            {"name": name, **column} for name, column in _valid_session_columns().items()
        ],
    )
    actual_name = "sessions_wrong_key"
    expected_name = f"{SESSIONS_TABLE_NAME}{POSTGRES_PRIMARY_KEY_SUFFIX}"
    monkeypatch.setattr(
        inspector,
        "get_pk_constraint",
        lambda _table_name: {
            "constrained_columns": [SESSION_ID_COLUMN],
            "name": actual_name,
        },
    )
    monkeypatch.setattr(inspector, "get_indexes", lambda _table_name: [])
    reason = (
        f"primary key constraint {actual_name!r} on {SESSIONS_TABLE_NAME} "
        f"must be named {expected_name!r}"
    )
    with (
        capture_logs() as logs,
        pytest.raises(MigrationSchemaError, match=re.escape(reason)),
    ):
        validate_existing_session_schema(inspector=inspector)
    assert any(
        entry["event"] == "migration.sessions.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == reason
        for entry in logs
    )
    engine.dispose()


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


def test_csrf_migration_rejects_a_missing_sessions_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """0003 fails typed and narrated when its required 0002 table is absent."""
    database = tmp_path / "migrations.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    config = Config(str(INI))
    command.upgrade(config, "0001_create_review_verdicts")
    command.stamp(config, "0002_create_sessions")
    with (
        capture_logs() as logs,
        pytest.raises(MigrationSchemaError, match="sessions table must exist"),
    ):
        command.upgrade(config, "head")
    assert any(
        entry["event"] == "migration.session_csrf.rejected"
        and entry["log_level"] == "warning"
        and entry["reason"] == "sessions table must exist before the CSRF expansion"
        for entry in logs
    )


def test_csrf_migration_expands_without_deleting_legacy_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """0003 adds a nullable column and preserves the old row across a re-run."""
    database = tmp_path / "migrations.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    config = Config(str(INI))
    command.upgrade(config, "0002_create_sessions")
    _insert_legacy_session(database=database)
    with capture_logs() as logs:
        command.upgrade(config, "head")
    assert any(
        entry["event"] == "migration.session_csrf.added" and entry["log_level"] == "debug"
        for entry in logs
    )
    command.stamp(config, "0002_create_sessions")
    with capture_logs() as logs:
        command.upgrade(config, "head")
    assert any(
        entry["event"] == "migration.session_csrf.exists" and entry["log_level"] == "debug"
        for entry in logs
    )
    engine = create_engine(f"sqlite:///{database}")
    try:
        columns = {column["name"]: column for column in inspect(engine).get_columns("sessions")}
        assert columns["csrf_token"]["nullable"] is True
        with engine.connect() as connection:
            rows = connection.execute(
                text("SELECT session_id, id_token, csrf_token FROM sessions")
            ).all()
        assert rows == [(SESSION_ROW["session_id"], SESSION_ROW["id_token"], None)]
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("column_definition", "expected_nullability"),
    [
        (f"{CSRF_TOKEN_COLUMN} VARCHAR(1) NULL", "nullable=True"),
        (
            f"{CSRF_TOKEN_COLUMN} VARCHAR({CSRF_TOKEN_LENGTH}) NOT NULL DEFAULT ''",
            "nullable=False",
        ),
    ],
)
def test_csrf_migration_rejects_a_divergent_existing_token_column(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    column_definition: str,
    expected_nullability: str,
) -> None:
    """An existing token column must have the approved type, length and nullability."""
    database = tmp_path / "migrations.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    config = Config(str(INI))
    command.upgrade(config, "0002_create_sessions")
    engine = create_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE sessions ADD COLUMN {column_definition}"))
    engine.dispose()
    expected = f"{CSRF_TOKEN_COLUMN} must be nullable String({CSRF_TOKEN_LENGTH})"
    with (
        capture_logs() as logs,
        pytest.raises(MigrationSchemaError, match=re.escape(expected)),
    ):
        command.upgrade(config, "head")
    assert any(
        entry["event"] == "migration.session_csrf.rejected"
        and entry["log_level"] == "warning"
        and expected in entry["reason"]
        and expected_nullability in entry["reason"]
        for entry in logs
    )

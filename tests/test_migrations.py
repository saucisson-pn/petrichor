"""Execution test of the Alembic framework (RB-05): upgrade head on a scratch DB."""

from pathlib import Path
from typing import TYPE_CHECKING

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

if TYPE_CHECKING:
    import pytest

INI = Path(__file__).resolve().parents[1] / "src/petrichor/infrastructure/store/alembic.ini"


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
    command.downgrade(config, "base")
    assert "review_verdicts" not in inspect(engine).get_table_names()

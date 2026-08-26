from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from app.db.session import create_sqlite_engine
from sqlalchemy import inspect


def migration_config(database: Path) -> Config:
    config = Config(str(Path(__file__).parents[3] / "alembic.ini"))
    config.set_main_option("database_url", f"sqlite:///{database.as_posix()}")
    return config


def test_migrations_upgrade_downgrade_and_upgrade_again(tmp_path: Path) -> None:
    database = tmp_path / "migration.db"
    config = migration_config(database)
    config.attributes["connection"] = create_sqlite_engine(database)

    command.upgrade(config, "head")
    inspector = inspect(config.attributes["connection"])
    tables = set(inspector.get_table_names())
    assert {"videos", "transcription_tasks", "transcripts", "engine_profiles"}.issubset(tables)

    command.downgrade(config, "base")
    command.upgrade(config, "head")

    inspector = inspect(config.attributes["connection"])
    assert "videos" in inspector.get_table_names()
    unique_names = {item.get("name") for item in inspector.get_unique_constraints("videos")}
    assert "uq_video_platform_id" in unique_names

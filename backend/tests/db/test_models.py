from __future__ import annotations

from pathlib import Path

import pytest
from app.db.base import Base
from app.db.models import EngineProfile, TranscriptionTask, Video
from app.db.session import create_sqlite_engine
from app.db.types import EngineKind, EngineMode, Platform, TaskStatus
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


def make_session(database: Path) -> Session:
    engine = create_sqlite_engine(database)
    Base.metadata.create_all(engine)
    return Session(engine)


def test_video_platform_and_platform_id_are_unique(tmp_path: Path) -> None:
    with make_session(tmp_path / "unique.db") as session:
        session.add(Video(platform=Platform.BILIBILI, platform_video_id="BV1", url="https://b.test/1"))
        session.commit()
        session.add(Video(platform=Platform.BILIBILI, platform_video_id="BV1", url="https://b.test/2"))

        with pytest.raises(IntegrityError):
            session.commit()


def test_deleting_video_cascades_to_tasks(tmp_path: Path) -> None:
    with make_session(tmp_path / "cascade.db") as session:
        video = Video(platform=Platform.DOUYIN, platform_video_id="123", url="https://d.test/123")
        video.tasks.append(TranscriptionTask(status=TaskStatus.WAITING))
        session.add(video)
        session.commit()
        session.delete(video)
        session.commit()

        assert session.query(TranscriptionTask).count() == 0


def test_engine_profile_stores_only_secret_reference(tmp_path: Path) -> None:
    with make_session(tmp_path / "engine.db") as session:
        profile = EngineProfile(
            name="remote-asr",
            kind=EngineKind.ASR,
            mode=EngineMode.OPENAI_COMPATIBLE,
            base_url="https://api.example.test/v1",
            model_name="whisper-1",
            api_key_ref="dpapi:asr:primary",
        )
        session.add(profile)
        session.commit()

        columns = {column.name for column in EngineProfile.__table__.columns}
        assert "api_key_ref" in columns
        assert "api_key" not in columns

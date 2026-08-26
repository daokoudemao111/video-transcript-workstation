from __future__ import annotations

from pathlib import Path

import pytest
from app.db.base import Base
from app.db.models import Artifact, TranscriptionTask, Video
from app.db.session import create_sqlite_engine
from app.db.types import ArtifactKind, Platform, TaskStatus
from app.media.cache import CachedArtifact
from app.pipeline.repository import PipelineRepository
from app.platforms.base import VideoDescriptor
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker


def make_repository(
    tmp_path: Path,
) -> tuple[PipelineRepository, sessionmaker[Session], int, int, Path]:
    runtime = tmp_path / ".runtime"
    engine = create_sqlite_engine(runtime / "database" / "pipeline.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory.begin() as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id="BV-old",
            url="https://www.bilibili.com/video/BV1xx411c7mD",
        )
        session.add(video)
        session.flush()
        task = TranscriptionTask(video_id=video.id, status=TaskStatus.PROCESSING)
        session.add(task)
        session.flush()
        return PipelineRepository(factory, runtime), factory, task.id, video.id, runtime


def test_repository_loads_task_video_and_updates_resolved_metadata(tmp_path: Path) -> None:
    repository, factory, task_id, video_id, _runtime = make_repository(tmp_path)
    loaded = repository.load(task_id)

    assert loaded.task.id == task_id
    assert loaded.video.id == video_id
    assert loaded.video.url == "https://www.bilibili.com/video/BV1xx411c7mD"

    descriptor = VideoDescriptor(
        platform=Platform.BILIBILI,
        video_id="BV1xx411c7mD",
        url="https://www.bilibili.com/video/BV1xx411c7mD",
        title="完整标题",
        author="作者",
        cover_url="https://i.example/cover.jpg",
        duration_seconds=42.5,
    )
    repository.update_video(video_id, descriptor)

    with factory() as session:
        video = session.get(Video, video_id)
        assert video is not None
        assert (
            video.platform_video_id,
            video.title,
            video.author,
            video.cover_url,
            video.duration_seconds,
        ) == ("BV1xx411c7mD", "完整标题", "作者", "https://i.example/cover.jpg", 42.5)


def test_repository_upserts_only_managed_complete_artifacts(tmp_path: Path) -> None:
    repository, factory, task_id, _video_id, runtime = make_repository(tmp_path)
    media = runtime / "media" / "video" / "bilibili" / "video.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"first")

    repository.save_artifact(
        task_id,
        ArtifactKind.VIDEO,
        CachedArtifact(media, size_bytes=5, checksum="checksum-one"),
    )
    repository.save_artifact(
        task_id,
        ArtifactKind.VIDEO,
        CachedArtifact(media, size_bytes=6, checksum="checksum-two"),
    )

    with factory() as session:
        rows = list(session.scalars(select(Artifact)))
        assert len(rows) == 1
        assert rows[0].path == str(media.resolve())
        assert rows[0].size_bytes == 6
        assert rows[0].checksum == "checksum-two"
        assert rows[0].complete is True

    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"outside")
    with pytest.raises(ValueError, match="outside managed runtime root"):
        repository.save_artifact(
            task_id,
            ArtifactKind.VIDEO,
            CachedArtifact(outside, size_bytes=7, checksum="outside"),
        )


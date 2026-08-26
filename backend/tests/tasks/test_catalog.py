from __future__ import annotations

from pathlib import Path

import pytest
from app.db.base import Base
from app.db.models import TranscriptionTask, Video
from app.db.session import create_sqlite_engine
from app.db.types import Platform, TaskStatus
from app.platforms.base import VideoDescriptor
from app.platforms.bilibili import BilibiliAdapter
from app.platforms.douyin import DouyinAdapter
from app.tasks.catalog import VideoImportService
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker


def make_service(database: Path) -> tuple[VideoImportService, sessionmaker[Session]]:
    engine = create_sqlite_engine(database)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    service = VideoImportService(factory, [BilibiliAdapter(), DouyinAdapter()])
    return service, factory


def test_import_recognizes_platform_creates_video_and_task(tmp_path: Path) -> None:
    service, factory = make_service(tmp_path / "catalog.db")

    imported = service.import_urls(
        [
            "https://www.bilibili.com/video/BV1abCDefGhI",
            "https://www.douyin.com/video/1234567890",
        ]
    )

    assert [item.platform for item in imported] == [Platform.BILIBILI, Platform.DOUYIN]
    with factory() as session:
        videos = list(session.scalars(select(Video).order_by(Video.id)))
        tasks = list(session.scalars(select(TranscriptionTask).order_by(TranscriptionTask.id)))
    assert [video.platform_video_id for video in videos] == ["BV1abCDefGhI", "1234567890"]
    assert [task.status for task in tasks] == [TaskStatus.WAITING, TaskStatus.WAITING]


def test_import_deduplicates_same_platform_and_video_id(tmp_path: Path) -> None:
    service, factory = make_service(tmp_path / "dedupe.db")
    urls = [
        "https://www.bilibili.com/video/BV1abCDefGhI?spm_id_from=333",
        "https://www.bilibili.com/video/BV1abCDefGhI",
    ]

    first = service.import_urls(urls)
    second = service.import_urls(urls[:1])

    assert len(first) == 1
    assert len(second) == 1
    assert second[0].video_id == first[0].video_id
    with factory() as session:
        assert session.query(Video).count() == 1
        assert session.query(TranscriptionTask).count() == 1


def test_import_reports_unsupported_or_invalid_url_without_partial_rows(tmp_path: Path) -> None:
    service, factory = make_service(tmp_path / "invalid.db")

    with pytest.raises(ValueError, match="暂不支持"):
        service.import_urls(["https://example.com/not-a-video"])
    with factory() as session:
        assert session.query(Video).count() == 0
        assert session.query(TranscriptionTask).count() == 0


def test_reimport_fills_missing_cover_from_new_platform_metadata(tmp_path: Path) -> None:
    engine = create_sqlite_engine(tmp_path / "cover.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    service = VideoImportService(factory, [BilibiliAdapter()])

    service.import_descriptors((VideoDescriptor(
        platform=Platform.BILIBILI, video_id="BV1abCDefGhI",
        url="https://www.bilibili.com/video/BV1abCDefGhI", title="标题",
        author="作者", cover_url=None, duration_seconds=None,
    ),))
    service.import_descriptors((VideoDescriptor(
        platform=Platform.BILIBILI, video_id="BV1abCDefGhI",
        url="https://www.bilibili.com/video/BV1abCDefGhI", title="标题",
        author="作者", cover_url="https://i.example/cover.jpg", duration_seconds=12,
    ),))

    with factory() as session:
        video = session.scalar(select(Video))
        assert video is not None
        assert video.cover_url == "https://i.example/cover.jpg"

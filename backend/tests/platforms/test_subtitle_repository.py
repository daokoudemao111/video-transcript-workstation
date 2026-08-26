from __future__ import annotations

from pathlib import Path

import pytest
from app.db.base import Base
from app.db.models import ASRSegment, SubtitleSegment, SubtitleSource, Video
from app.db.session import create_sqlite_engine
from app.db.types import Platform
from app.fusion import FusionRepository
from app.platforms.base import SubtitleDocument, SubtitleSegmentData
from app.platforms.subtitles import SubtitlePersistenceError, SubtitleRepository
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker


def make_repository(
    database: Path,
) -> tuple[SubtitleRepository, sessionmaker[Session]]:
    engine = create_sqlite_engine(database)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False, class_=Session)
    return SubtitleRepository(factory), factory


def add_video(factory: sessionmaker[Session]) -> int:
    with factory.begin() as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id="BV-subtitle",
            url="https://www.bilibili.com/video/BV-subtitle",
        )
        session.add(video)
        session.flush()
        return video.id


def document(
    text_value: str,
    *,
    start_seconds: float = 0.0014,
    end_seconds: float = 0.8016,
    confidence: float | None = 0.85,
) -> SubtitleDocument:
    return SubtitleDocument(
        language="zh-CN",
        source_kind="platform",
        segments=(
            SubtitleSegmentData(
                start_seconds,
                end_seconds,
                text_value,
                confidence,
            ),
        ),
    )


def segment_texts(factory: sessionmaker[Session], source_id: int) -> list[str]:
    with factory() as session:
        return list(
            session.scalars(
                select(SubtitleSegment.text)
                .where(SubtitleSegment.source_id == source_id)
                .order_by(SubtitleSegment.id)
            )
        )


def test_capture_persists_timeline_and_keeps_history(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "history.db")
    video_id = add_video(factory)

    first = repository.capture(video_id, document("旧字幕"))
    latest = repository.capture(video_id, document("  新字幕  "))

    assert latest.id > first.id
    assert segment_texts(factory, first.id) == ["旧字幕"]
    assert segment_texts(factory, latest.id) == ["新字幕"]
    with factory() as session:
        segment = session.scalar(
            select(SubtitleSegment).where(SubtitleSegment.source_id == latest.id)
        )
        assert segment is not None
        assert (segment.start_ms, segment.end_ms) == (1, 802)
        assert segment.confidence == 0.85


def test_no_subtitle_capture_prevents_stale_reuse(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "none.db")
    video_id = add_video(factory)
    repository.capture(video_id, document("旧字幕"))
    empty = repository.capture(video_id, None)
    with factory.begin() as session:
        session.add(
            ASRSegment(
                video_id=video_id,
                start_ms=0,
                end_ms=800,
                text="完整识别",
                confidence=0.9,
                model_name="test",
            )
        )

    assert empty.source_type == "none"
    assert segment_texts(factory, empty.id) == []
    assert FusionRepository(factory).load_input(video_id).platform_segments == ()


@pytest.mark.parametrize(
    "invalid_document",
    [
        document("文本", start_seconds=-0.1),
        document("文本", start_seconds=1.0, end_seconds=1.0),
        document("   "),
        document("文本", confidence=-0.1),
        document("文本", confidence=1.1),
    ],
)
def test_invalid_subtitle_segments_are_rejected(
    tmp_path: Path, invalid_document: SubtitleDocument
) -> None:
    repository, factory = make_repository(tmp_path / "invalid.db")
    video_id = add_video(factory)

    with pytest.raises(SubtitlePersistenceError, match="平台字幕段无效"):
        repository.capture(video_id, invalid_document)

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(SubtitleSource)) == 0


def test_capture_rejects_missing_video(tmp_path: Path) -> None:
    repository, _factory = make_repository(tmp_path / "missing.db")

    with pytest.raises(SubtitlePersistenceError, match="视频不存在"):
        repository.capture(999, document("字幕"))


def test_segment_failure_rolls_back_new_capture(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "rollback.db")
    video_id = add_video(factory)
    old = repository.capture(video_id, document("旧字幕"))
    with factory.begin() as session:
        session.execute(
            text(
                """
                CREATE TRIGGER reject_subtitle
                BEFORE INSERT ON subtitle_segments
                WHEN NEW.text = '禁止保存'
                BEGIN
                    SELECT RAISE(ABORT, 'forbidden subtitle');
                END
                """
            )
        )

    with pytest.raises(SubtitlePersistenceError, match="旧字幕已保留") as captured:
        repository.capture(video_id, document("禁止保存"))

    assert captured.value.__cause__ is None
    with factory() as session:
        assert list(session.scalars(select(SubtitleSource.id))) == [old.id]
        assert segment_texts(factory, old.id) == ["旧字幕"]

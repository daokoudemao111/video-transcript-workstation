from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.db.base import Base
from app.db.models import (
    ASRSegment,
    SubtitleSegment,
    SubtitleSource,
    Transcript,
    TranscriptConflict,
    TranscriptSegment,
    Video,
)
from app.db.session import create_sqlite_engine
from app.db.types import ConflictStatus, Platform
from app.fusion import (
    ConflictData,
    ConflictReason,
    FusedSegmentData,
    FusedSource,
    FusionPersistenceError,
    FusionResult,
)
from app.fusion.repository import FusionRepository
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker


def make_repository(
    database: Path,
) -> tuple[FusionRepository, sessionmaker[Session]]:
    engine = create_sqlite_engine(database)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False, class_=Session)
    return FusionRepository(factory), factory


def add_video(factory: sessionmaker[Session], platform_id: str = "BV-fusion") -> int:
    with factory.begin() as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id=platform_id,
            url=f"https://www.bilibili.com/video/{platform_id}",
        )
        session.add(video)
        session.flush()
        return video.id


def add_asr(
    factory: sessionmaker[Session],
    video_id: int,
    *values: tuple[int, int, str, float],
) -> None:
    with factory.begin() as session:
        session.add_all(
            ASRSegment(
                video_id=video_id,
                start_ms=start,
                end_ms=end,
                text=value,
                confidence=confidence,
                model_name="test-asr",
            )
            for start, end, value, confidence in values
        )


def result(text_value: str, *, conflict: bool) -> FusionResult:
    fused = FusedSegmentData(
        start_ms=0,
        end_ms=800,
        text=text_value,
        source=FusedSource.CONFLICT if conflict else FusedSource.MATCHED,
        confidence=0.75,
        has_conflict=conflict,
    )
    conflicts = (
        ConflictData(
            start_ms=0,
            end_ms=800,
            platform_text="平台候选",
            asr_text="ASR候选",
            reason=ConflictReason.TEXT_MISMATCH,
        ),
    ) if conflict else ()
    return FusionResult(
        segments=(fused,),
        conflicts=conflicts,
        fused_text=text_value,
        algorithm_info={"algorithm": "ordered-dp-conservative", "version": 1},
    )


def test_load_input_uses_latest_subtitle_source_and_all_asr_segments(
    tmp_path: Path,
) -> None:
    repository, factory = make_repository(tmp_path / "load.db")
    video_id = add_video(factory)
    with factory.begin() as session:
        old_source = SubtitleSource(
            video_id=video_id, source_type="platform", language="zh"
        )
        old_source.segments.append(
            SubtitleSegment(start_ms=0, end_ms=800, text="旧字幕", confidence=None)
        )
        latest_source = SubtitleSource(
            video_id=video_id, source_type="platform", language="zh"
        )
        latest_source.segments.append(
            SubtitleSegment(start_ms=0, end_ms=800, text="最新字幕", confidence=0.8)
        )
        session.add_all([old_source, latest_source])
    add_asr(
        factory,
        video_id,
        (1000, 1800, "第二段", 0.8),
        (0, 800, "第一段", 0.9),
    )

    loaded = repository.load_input(video_id)

    assert [item.text for item in loaded.platform_segments] == ["最新字幕"]
    assert [item.text for item in loaded.asr_segments] == ["第一段", "第二段"]


def test_load_input_allows_missing_subtitles_but_requires_complete_asr(
    tmp_path: Path,
) -> None:
    repository, factory = make_repository(tmp_path / "optional-subtitles.db")
    video_id = add_video(factory)
    add_asr(factory, video_id, (0, 800, "完整识别", 0.9))

    loaded = repository.load_input(video_id)

    assert loaded.platform_segments == ()
    assert [item.text for item in loaded.asr_segments] == ["完整识别"]


def test_load_input_rejects_missing_video_or_asr(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "missing.db")
    video_id = add_video(factory)

    with pytest.raises(FusionPersistenceError, match="没有完整音频识别结果"):
        repository.load_input(video_id)
    with pytest.raises(FusionPersistenceError, match="视频不存在"):
        repository.load_input(999)


def test_replace_result_replaces_rows_preserves_sources_and_merges_model_info(
    tmp_path: Path,
) -> None:
    repository, factory = make_repository(tmp_path / "replace.db")
    video_id = add_video(factory)
    add_asr(factory, video_id, (0, 800, "ASR原文", 0.9))
    with factory.begin() as session:
        source = SubtitleSource(video_id=video_id, source_type="platform", language="zh")
        source.segments.append(
            SubtitleSegment(start_ms=0, end_ms=800, text="平台原文", confidence=None)
        )
        session.add(source)
        session.add(
            Transcript(
                video_id=video_id,
                asr_text="ASR原文",
                optimized_text="保留优化稿",
                model_info=json.dumps({"model_name": "test-asr"}),
            )
        )

    first = repository.replace_result(video_id, result("旧融合", conflict=True))
    saved = repository.replace_result(video_id, result("新融合", conflict=False))

    assert saved.id == first.id
    assert saved.fused_text == "新融合"
    assert saved.asr_text == "ASR原文"
    assert saved.optimized_text == "保留优化稿"
    assert json.loads(saved.model_info or "{}") == {
        "fusion": {"algorithm": "ordered-dp-conservative", "version": 1},
        "model_name": "test-asr",
    }
    with factory() as session:
        segment_texts = list(
            session.scalars(
                select(TranscriptSegment.text).where(
                    TranscriptSegment.transcript_id == saved.id
                )
            )
        )
        conflict_count = session.scalar(
            select(func.count())
            .select_from(TranscriptConflict)
            .where(TranscriptConflict.transcript_id == saved.id)
        )
        assert segment_texts == ["新融合"]
        assert conflict_count == 0
        assert session.scalar(select(func.count()).select_from(ASRSegment)) == 1
        assert session.scalar(select(func.count()).select_from(SubtitleSegment)) == 1


def test_replace_result_creates_transcript_and_maps_conflict_fields(
    tmp_path: Path,
) -> None:
    repository, factory = make_repository(tmp_path / "create.db")
    video_id = add_video(factory)

    saved = repository.replace_result(video_id, result("冲突显示", conflict=True))

    with factory() as session:
        segment = session.scalar(
            select(TranscriptSegment).where(TranscriptSegment.transcript_id == saved.id)
        )
        conflict = session.scalar(
            select(TranscriptConflict).where(
                TranscriptConflict.transcript_id == saved.id
            )
        )
        assert segment is not None
        assert segment.source == FusedSource.CONFLICT.value
        assert segment.has_conflict is True
        assert conflict is not None
        assert conflict.reason == ConflictReason.TEXT_MISMATCH.value
        assert conflict.status is ConflictStatus.PENDING
        assert conflict.selected_text is None


def test_replace_result_rejects_missing_video(tmp_path: Path) -> None:
    repository, _factory = make_repository(tmp_path / "missing-save.db")

    with pytest.raises(FusionPersistenceError, match="视频不存在"):
        repository.replace_result(999, result("不应保存", conflict=False))


def test_insert_failure_rolls_back_previous_fusion_result(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "rollback.db")
    video_id = add_video(factory)
    saved = repository.replace_result(video_id, result("旧融合", conflict=True))
    with factory.begin() as session:
        session.execute(
            text(
                """
                CREATE TRIGGER reject_forbidden_fusion
                BEFORE INSERT ON transcript_segments
                WHEN NEW.text = '触发回滚'
                BEGIN
                    SELECT RAISE(ABORT, 'forbidden fusion text');
                END
                """
            )
        )

    with pytest.raises(FusionPersistenceError, match="旧结果已保留") as captured:
        repository.replace_result(video_id, result("触发回滚", conflict=False))
    assert captured.value.__cause__ is None

    with factory() as session:
        unchanged = session.get(Transcript, saved.id)
        assert unchanged is not None
        assert unchanged.fused_text == "旧融合"
        assert list(
            session.scalars(
                select(TranscriptSegment.text).where(
                    TranscriptSegment.transcript_id == saved.id
                )
            )
        ) == ["旧融合"]
        assert session.scalar(
            select(func.count())
            .select_from(TranscriptConflict)
            .where(TranscriptConflict.transcript_id == saved.id)
        ) == 1

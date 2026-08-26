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
    TranscriptionTask,
    TranscriptSegment,
    Video,
)
from app.db.session import create_sqlite_engine
from app.db.types import ConflictStatus, Platform
from app.optimization.types import OptimizationChapter, OptimizationResult
from app.transcripts.errors import TranscriptNotFoundError
from app.transcripts.repository import TranscriptRepository
from app.transcripts.types import OptimizedTranscriptView
from sqlalchemy.orm import Session, sessionmaker


def seed(tmp_path: Path, *, with_content: bool = True) -> tuple[sessionmaker[Session], int, int]:
    engine = create_sqlite_engine(tmp_path / "transcripts.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory.begin() as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id="BV1xx411c7mD",
            url="https://www.bilibili.com/video/BV1xx411c7mD",
        )
        session.add(video)
        session.flush()
        task = TranscriptionTask(video_id=video.id)
        session.add(task)
        session.flush()
        if with_content:
            old_source = SubtitleSource(video_id=video.id, source_type="old", language="zh")
            source = SubtitleSource(video_id=video.id, source_type="manual", language="zh")
            session.add_all([old_source, source])
            session.flush()
            session.add_all(
                [
                    SubtitleSegment(
                        source_id=old_source.id,
                        start_ms=0,
                        end_ms=100,
                        text="旧字幕",
                    ),
                    SubtitleSegment(
                        source_id=source.id,
                        start_ms=1000,
                        end_ms=1500,
                        text="平台第二句",
                        confidence=0.8,
                    ),
                    SubtitleSegment(
                        source_id=source.id,
                        start_ms=0,
                        end_ms=900,
                        text="平台字幕",
                        confidence=0.9,
                    ),
                ]
            )
            session.add_all(
                [
                    ASRSegment(
                        video_id=video.id,
                        start_ms=900,
                        end_ms=1500,
                        text="语音第二句",
                        confidence=0.7,
                    ),
                    ASRSegment(
                        video_id=video.id,
                        start_ms=0,
                        end_ms=800,
                        text="语音识别",
                        confidence=0.95,
                    ),
                ]
            )
            old_transcript = Transcript(video_id=video.id, fused_text="旧融合稿")
            transcript = Transcript(
                video_id=video.id,
                asr_text="语音识别\n语音第二句",
                fused_text="融合原始稿",
                optimized_text="手工优化稿",
                language="zh",
                model_info=json.dumps(
                    {
                        "model_name": "large-v3",
                        "api_key": "must-hide",
                        "parameters": {
                            "device": "cuda",
                            "access_token": "must-hide",
                        },
                    }
                ),
            )
            session.add_all([old_transcript, transcript])
            session.flush()
            session.add_all(
                [
                    TranscriptSegment(
                        transcript_id=transcript.id,
                        start_ms=900,
                        end_ms=1500,
                        text="融合第二句",
                        source="matched",
                        confidence=0.8,
                    ),
                    TranscriptSegment(
                        transcript_id=transcript.id,
                        start_ms=0,
                        end_ms=800,
                        text="融合第一句",
                        source="matched",
                        confidence=0.9,
                        has_conflict=True,
                    ),
                    TranscriptConflict(
                        transcript_id=transcript.id,
                        start_ms=0,
                        end_ms=800,
                        platform_text="平台候选",
                        asr_text="ASR候选",
                        reason="text_mismatch",
                        status=ConflictStatus.PENDING,
                    ),
                ]
            )
        return factory, task.id, video.id


def test_detail_maps_latest_four_views_conflicts_and_safe_metadata(tmp_path: Path) -> None:
    factory, task_id, _video_id = seed(tmp_path)

    detail = TranscriptRepository(factory).get_detail(task_id)

    assert [item.text for item in detail.platform.segments] == ["平台字幕", "平台第二句"]
    assert [item.text for item in detail.asr.segments] == ["语音识别", "语音第二句"]
    assert detail.fused.text == "融合原始稿"
    assert [item.text for item in detail.fused.segments] == ["融合第一句", "融合第二句"]
    assert detail.fused.conflicts[0].platform_text == "平台候选"
    assert detail.fused.conflicts[0].asr_text == "ASR候选"
    assert detail.optimized.article == "手工优化稿"
    assert detail.optimized.legacy is True
    assert detail.language == "zh"
    assert detail.model_info == {
        "model_name": "large-v3",
        "parameters": {"device": "cuda"},
    }


def test_valid_empty_detail_has_specific_messages(tmp_path: Path) -> None:
    factory, task_id, _video_id = seed(tmp_path, with_content=False)

    detail = TranscriptRepository(factory).get_detail(task_id)

    assert detail.platform.empty_message == "尚未读取到平台字幕"
    assert detail.asr.empty_message == "尚未完成完整音频识别"
    assert detail.fused.empty_message == "尚未生成融合原始稿"
    assert detail.optimized.available is False
    assert detail.optimized.article is None
    assert detail.model_info == {}


def test_malformed_model_info_becomes_empty_mapping(tmp_path: Path) -> None:
    factory, task_id, video_id = seed(tmp_path, with_content=False)
    with factory.begin() as session:
        session.add(Transcript(video_id=video_id, model_info="not-json"))

    assert TranscriptRepository(factory).get_detail(task_id).model_info == {}


def test_save_optimized_changes_only_optimized_text_and_can_clear(tmp_path: Path) -> None:
    factory, task_id, video_id = seed(tmp_path)
    with factory() as session:
        before = (
            session.query(SubtitleSource).count(),
            session.query(ASRSegment).count(),
            session.query(TranscriptSegment).count(),
            session.query(TranscriptConflict).count(),
        )

    repository = TranscriptRepository(factory)
    assert repository.save_optimized(task_id, "  手工内容\n保留内部格式  ") == (
        "手工内容\n保留内部格式"
    )
    assert repository.save_optimized(task_id, "   ") is None

    with factory() as session:
        transcript = (
            session.query(Transcript)
            .filter_by(video_id=video_id)
            .order_by(Transcript.id.desc())
            .first()
        )
        assert transcript is not None and transcript.optimized_text is None
        after = (
            session.query(SubtitleSource).count(),
            session.query(ASRSegment).count(),
            session.query(TranscriptSegment).count(),
            session.query(TranscriptConflict).count(),
        )
    assert after == before


def test_save_creates_transcript_and_missing_task_is_reported(tmp_path: Path) -> None:
    factory, task_id, video_id = seed(tmp_path, with_content=False)
    repository = TranscriptRepository(factory)

    assert repository.save_optimized(task_id, "首份手工稿") == "首份手工稿"
    with factory() as session:
        assert session.query(Transcript).filter_by(video_id=video_id).one().optimized_text == (
            "首份手工稿"
        )

    with pytest.raises(TranscriptNotFoundError):
        repository.get_detail(9999)
    with pytest.raises(TranscriptNotFoundError):
        repository.save_optimized(9999, "内容")


def test_structured_optimization_round_trips_in_existing_column(tmp_path: Path) -> None:
    factory, task_id, _ = seed(tmp_path)
    result = OptimizationResult(
        summary="视频总结",
        chapters=(OptimizationChapter(0, 60000, "开场", "介绍背景"),),
        article="适合阅读的正文",
    )
    repository = TranscriptRepository(factory)
    repository.save_optimization(task_id, result)

    assert repository.get_detail(task_id).optimized == OptimizedTranscriptView(
        summary="视频总结",
        chapters=result.chapters,
        article="适合阅读的正文",
        available=True,
        legacy=False,
    )


def test_legacy_plain_text_becomes_article(tmp_path: Path) -> None:
    factory, task_id, _ = seed(tmp_path)

    optimized = TranscriptRepository(factory).get_detail(task_id).optimized

    assert optimized.article == "手工优化稿"
    assert optimized.summary is None
    assert optimized.chapters == ()
    assert optimized.legacy is True

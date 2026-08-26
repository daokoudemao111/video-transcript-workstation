from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.asr.errors import ASRPersistenceError
from app.asr.repository import ASRRepository
from app.asr.types import ASRResult, ASRSegmentData
from app.db.base import Base
from app.db.models import ASRSegment, Transcript, Video
from app.db.session import create_sqlite_engine
from app.db.types import EngineMode, Platform
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker


def make_repository(database: Path) -> tuple[ASRRepository, sessionmaker[Session]]:
    engine = create_sqlite_engine(database)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    return ASRRepository(factory), factory


def add_video(factory: sessionmaker[Session], platform_id: str = "BV1") -> int:
    with factory.begin() as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id=platform_id,
            url=f"https://b.test/{platform_id}",
        )
        session.add(video)
        session.flush()
        return video.id


def make_result(*texts: str) -> ASRResult:
    segments = tuple(
        ASRSegmentData(
            start_ms=index * 1_000,
            end_ms=index * 1_000 + 800,
            text=value,
            confidence=0.9 - index * 0.1,
        )
        for index, value in enumerate(texts)
    )
    return ASRResult(
        segments=segments,
        full_text="\n".join(texts),
        language="zh",
        model_name="offline-test",
        mode=EngineMode.LOCAL,
        model_info={"z_device": "test", "a_batch_size": 1},
    )


def segment_texts(factory: sessionmaker[Session], video_id: int) -> list[str]:
    with factory() as session:
        statement = (
            select(ASRSegment)
            .where(ASRSegment.video_id == video_id)
            .order_by(ASRSegment.start_ms)
        )
        return [segment.text for segment in session.scalars(statement)]


def test_replace_result_replaces_segments_and_updates_latest_transcript(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "asr.db")
    video_id = add_video(factory)
    with factory.begin() as session:
        older = Transcript(video_id=video_id, asr_text="更早")
        latest = Transcript(
            video_id=video_id,
            asr_text="旧识别稿",
            fused_text="保留融合稿",
            optimized_text="保留优化稿",
        )
        session.add_all([older, latest])
        session.flush()
        latest_id = latest.id

    repository.replace_result(video_id, make_result("第一次"))
    saved = repository.replace_result(video_id, make_result("第二次", "第二段"))

    assert saved.id == latest_id
    assert segment_texts(factory, video_id) == ["第二次", "第二段"]
    with factory() as session:
        transcript = session.get(Transcript, latest_id)
        assert transcript is not None
        assert transcript.asr_text == "第二次\n第二段"
        assert transcript.fused_text == "保留融合稿"
        assert transcript.optimized_text == "保留优化稿"
        assert transcript.language == "zh"
        assert transcript.model_info == json.dumps(
            {
                "mode": "local",
                "model_name": "offline-test",
                "parameters": {"a_batch_size": 1, "z_device": "test"},
            },
            ensure_ascii=True,
            sort_keys=True,
        )


def test_replace_result_creates_transcript_when_none_exists(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "create.db")
    video_id = add_video(factory)

    saved = repository.replace_result(video_id, make_result("新识别稿"))

    with factory() as session:
        transcripts = list(
            session.scalars(select(Transcript).where(Transcript.video_id == video_id))
        )
    assert [item.id for item in transcripts] == [saved.id]
    assert saved.asr_text == "新识别稿"


def test_insert_failure_rolls_back_deleted_segments_and_transcript(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "rollback.db")
    video_id = add_video(factory)
    original = repository.replace_result(video_id, make_result("旧结果"))
    with factory.begin() as session:
        session.execute(
            text(
                """
                CREATE TRIGGER reject_forbidden_asr
                BEFORE INSERT ON asr_segments
                WHEN NEW.text = '触发回滚'
                BEGIN
                    SELECT RAISE(ABORT, 'forbidden ASR text');
                END
                """
            )
        )

    with pytest.raises(ASRPersistenceError, match="persist ASR result") as captured:
        repository.replace_result(video_id, make_result("触发回滚"))
    assert captured.value.__cause__ is None

    assert segment_texts(factory, video_id) == ["旧结果"]
    with factory() as session:
        unchanged = session.get(Transcript, original.id)
        assert unchanged is not None
        assert unchanged.asr_text == "旧结果"


def test_failed_video_does_not_roll_back_another_video(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "isolation.db")
    first_id = add_video(factory, "BV-first")
    second_id = add_video(factory, "BV-second")
    repository.replace_result(second_id, make_result("第二个已保存"))
    with factory.begin() as session:
        session.execute(
            text(
                f"""
                CREATE TRIGGER reject_first_video_asr
                BEFORE INSERT ON asr_segments
                WHEN NEW.video_id = {int(first_id)}
                BEGIN
                    SELECT RAISE(ABORT, 'first video failed');
                END
                """
            )
        )

    with pytest.raises(ASRPersistenceError):
        repository.replace_result(first_id, make_result("失败"))

    assert segment_texts(factory, second_id) == ["第二个已保存"]


def test_missing_video_is_rejected_without_creating_rows(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "missing.db")

    with pytest.raises(ASRPersistenceError, match="Video 999 was not found"):
        repository.replace_result(999, make_result("不应保存"))

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(ASRSegment)) == 0

from pathlib import Path

import pytest
from app.db.base import Base
from app.db.models import (
    Artifact,
    ASRSegment,
    ExportRecord,
    SubtitleSegment,
    SubtitleSource,
    TaskEvent,
    Transcript,
    TranscriptConflict,
    TranscriptionTask,
    TranscriptSegment,
    Video,
)
from app.db.session import create_sqlite_engine
from app.db.types import ArtifactKind, ConflictStatus, Platform, TaskStatus
from app.tasks.deletion import (
    TaskDeletionError,
    TaskDeletionService,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker


def make_factories(
    database: Path,
) -> tuple[sessionmaker[Session], sessionmaker[Session]]:
    engine = create_sqlite_engine(database)
    Base.metadata.create_all(engine)
    normal = sessionmaker(engine, expire_on_commit=False, class_=Session)

    class FailingCommitSession(Session):
        def flush(self, objects: object = None) -> None:
            raise RuntimeError("simulated commit failure")

    failing = sessionmaker(engine, expire_on_commit=False, class_=FailingCommitSession)
    return normal, failing


def add_task_with_files(
    factory: sessionmaker[Session], runtime_root: Path, status: TaskStatus
) -> tuple[int, int, Path, Path]:
    media_path = runtime_root / "media" / "video" / "video.mp4"
    export_path = runtime_root / "exports" / "transcript.md"
    media_path.parent.mkdir(parents=True, exist_ok=True)
    export_path.parent.mkdir(parents=True, exist_ok=True)
    media_path.write_text("video", encoding="utf-8")
    export_path.write_text("transcript", encoding="utf-8")
    with factory.begin() as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id="BV-delete",
            title="待删除视频",
            url="https://www.bilibili.com/video/BV-delete",
        )
        session.add(video)
        session.flush()
        task = TranscriptionTask(video_id=video.id, status=status)
        subtitle = SubtitleSource(video_id=video.id, source_type="platform")
        asr_segment = ASRSegment(
            video_id=video.id,
            start_ms=0,
            end_ms=1000,
            text="识别内容",
            confidence=0.9,
        )
        transcript = Transcript(video_id=video.id, fused_text="正文")
        session.add_all([task, subtitle, asr_segment, transcript])
        session.flush()
        session.add_all(
            [
                TaskEvent(task_id=task.id, event_type="cancel"),
                Artifact(
                    task_id=task.id,
                    kind=ArtifactKind.VIDEO,
                    path=str(media_path),
                    complete=True,
                ),
                SubtitleSegment(
                    source_id=subtitle.id,
                    start_ms=0,
                    end_ms=1000,
                    text="平台字幕",
                ),
                TranscriptSegment(
                    transcript_id=transcript.id,
                    start_ms=0,
                    end_ms=1000,
                    text="融合内容",
                    source="fused",
                ),
                TranscriptConflict(
                    transcript_id=transcript.id,
                    start_ms=0,
                    end_ms=1000,
                    platform_text="平台字幕",
                    asr_text="识别内容",
                    reason="文本不一致",
                    status=ConflictStatus.PENDING,
                ),
                ExportRecord(
                    transcript_id=transcript.id,
                    format="markdown",
                    path=str(export_path),
                ),
            ]
        )
        return task.id, video.id, media_path, export_path


def test_delete_cancelled_task_removes_video_records_and_runtime_files(
    tmp_path: Path,
) -> None:
    runtime_root = tmp_path / ".runtime"
    factory, _ = make_factories(runtime_root / "database" / "delete.db")
    task_id, _video_id, media_path, export_path = add_task_with_files(
        factory, runtime_root, TaskStatus.CANCELLED
    )

    TaskDeletionService(factory, runtime_root).delete(task_id)

    assert not media_path.exists()
    assert not export_path.exists()
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Video)) == 0
        assert session.scalar(select(func.count()).select_from(TranscriptionTask)) == 0
        assert session.scalar(select(func.count()).select_from(Transcript)) == 0
        assert session.scalar(select(func.count()).select_from(Artifact)) == 0
        assert session.scalar(select(func.count()).select_from(ExportRecord)) == 0
        assert session.scalar(select(func.count()).select_from(TaskEvent)) == 0
        assert session.scalar(select(func.count()).select_from(SubtitleSource)) == 0
        assert session.scalar(select(func.count()).select_from(SubtitleSegment)) == 0
        assert session.scalar(select(func.count()).select_from(ASRSegment)) == 0
        assert session.scalar(select(func.count()).select_from(TranscriptSegment)) == 0
        assert session.scalar(select(func.count()).select_from(TranscriptConflict)) == 0


def test_delete_accepts_task_that_is_not_processing(tmp_path: Path) -> None:
    runtime_root = tmp_path / ".runtime"
    factory, _ = make_factories(runtime_root / "database" / "status.db")
    task_id, _, media_path, _ = add_task_with_files(
        factory, runtime_root, TaskStatus.FAILED
    )

    TaskDeletionService(factory, runtime_root).delete(task_id)

    assert not media_path.exists()
    with factory() as session:
        assert session.get(TranscriptionTask, task_id) is None


def test_delete_rejects_recorded_path_outside_runtime(tmp_path: Path) -> None:
    runtime_root = tmp_path / ".runtime"
    factory, _ = make_factories(runtime_root / "database" / "outside.db")
    task_id, _, media_path, _ = add_task_with_files(
        factory, runtime_root, TaskStatus.CANCELLED
    )
    outside = tmp_path / "do-not-delete.mp4"
    outside.write_text("keep", encoding="utf-8")
    with factory.begin() as session:
        artifact = session.scalar(select(Artifact).where(Artifact.task_id == task_id))
        assert artifact is not None
        artifact.path = str(outside)

    with pytest.raises(TaskDeletionError, match="运行目录"):
        TaskDeletionService(factory, runtime_root).delete(task_id)

    assert outside.exists()
    assert media_path.exists()


def test_delete_rejects_protected_runtime_paths(tmp_path: Path) -> None:
    runtime_root = tmp_path / ".runtime"
    database = runtime_root / "database" / "protected.db"
    factory, _ = make_factories(database)
    task_id, _, media_path, _ = add_task_with_files(
        factory, runtime_root, TaskStatus.CANCELLED
    )
    with factory.begin() as session:
        artifact = session.scalar(select(Artifact).where(Artifact.task_id == task_id))
        assert artifact is not None
        artifact.path = str(database)

    with pytest.raises(TaskDeletionError, match="媒体或导出目录"):
        TaskDeletionService(factory, runtime_root).delete(task_id)

    assert database.exists()
    assert media_path.exists()


def test_delete_restores_files_when_database_commit_fails(tmp_path: Path) -> None:
    runtime_root = tmp_path / ".runtime"
    factory, failing_factory = make_factories(
        runtime_root / "database" / "rollback.db"
    )
    task_id, _, media_path, export_path = add_task_with_files(
        factory, runtime_root, TaskStatus.CANCELLED
    )

    with pytest.raises(TaskDeletionError, match="删除任务失败"):
        TaskDeletionService(failing_factory, runtime_root).delete(task_id)

    assert media_path.read_text(encoding="utf-8") == "video"
    assert export_path.read_text(encoding="utf-8") == "transcript"
    with factory() as session:
        assert session.get(TranscriptionTask, task_id) is not None

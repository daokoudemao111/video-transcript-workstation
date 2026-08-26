from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.paths import ensure_inside_runtime
from app.db.models import Artifact, ExportRecord, Transcript, TranscriptionTask, Video
from app.db.types import TaskStatus
from app.tasks.repository import TaskNotFoundError


class TaskDeletionError(RuntimeError):
    pass


class TaskDeleteConflictError(TaskDeletionError):
    pass


class TaskDeletionService:
    def __init__(
        self, session_factory: sessionmaker[Session], runtime_root: Path
    ) -> None:
        self._session_factory = session_factory
        self._runtime_root = runtime_root.resolve()

    def delete(
        self, task_id: int, stop_processing: Callable[[int], None] | None = None
    ) -> None:
        try:
            with self._session_factory() as session:
                task = session.get(TranscriptionTask, task_id)
                if task is None:
                    raise TaskNotFoundError(f"Task {task_id} was not found")
                processing = task.status is TaskStatus.PROCESSING
        except TaskNotFoundError:
            raise
        except Exception as error:
            raise TaskDeletionError("删除任务失败，文件和记录已保留") from error
        if processing:
            if stop_processing is None:
                raise TaskDeleteConflictError("正在处理的任务必须先停止后才能删除")
            stop_processing(task_id)
        recycle_root = (
            self._runtime_root / "temp" / f"task-delete-{task_id}-{uuid4().hex}"
        )
        moved: list[tuple[Path, Path]] = []
        try:
            with self._session_factory.begin() as session:
                task = session.get(TranscriptionTask, task_id)
                if task is None:
                    raise TaskNotFoundError(f"Task {task_id} was not found")
                if task.status is TaskStatus.PROCESSING:
                    raise TaskDeleteConflictError("任务仍在处理中，请稍后重试删除")
                video = session.get(Video, task.video_id)
                if video is None:
                    raise TaskDeletionError("任务关联的视频不存在，无法安全删除")

                paths = self._collect_paths(session, video.id)
                safe_paths = [self._safe_path(path) for path in paths]
                existing_paths = list(dict.fromkeys(path for path in safe_paths if path.exists()))
                if existing_paths:
                    recycle_root.mkdir(parents=True, exist_ok=False)
                for index, source in enumerate(existing_paths):
                    recycled = recycle_root / f"{index:04d}-{source.name}"
                    shutil.move(str(source), str(recycled))
                    moved.append((source, recycled))

                session.delete(video)
        except (TaskNotFoundError, TaskDeleteConflictError, TaskDeletionError):
            self._restore(moved)
            self._remove_recycle_root(recycle_root)
            raise
        except Exception as error:
            self._restore(moved)
            self._remove_recycle_root(recycle_root)
            raise TaskDeletionError("删除任务失败，文件和记录已保留") from error
        self._remove_recycle_root(recycle_root)

    def _collect_paths(self, session: Session, video_id: int) -> list[str]:
        artifact_paths = session.scalars(
            select(Artifact.path)
            .join(TranscriptionTask, TranscriptionTask.id == Artifact.task_id)
            .where(TranscriptionTask.video_id == video_id)
        )
        export_paths = session.scalars(
            select(ExportRecord.path)
            .join(Transcript, Transcript.id == ExportRecord.transcript_id)
            .where(Transcript.video_id == video_id)
        )
        return [*artifact_paths, *export_paths]

    def _safe_path(self, raw_path: str) -> Path:
        try:
            safe_path = ensure_inside_runtime(
                self._runtime_root, Path(raw_path), "task deletion path"
            )
        except ValueError as error:
            raise TaskDeletionError(
                "任务文件不在项目运行目录内，已阻止删除"
            ) from error
        relative = safe_path.relative_to(self._runtime_root)
        if not relative.parts or relative.parts[0] not in {"media", "exports", "temp"}:
            raise TaskDeletionError(
                "任务文件不在媒体或导出目录内，已阻止删除"
            )
        return safe_path

    @staticmethod
    def _restore(moved: list[tuple[Path, Path]]) -> None:
        for original, recycled in reversed(moved):
            if not recycled.exists():
                continue
            original.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(recycled), str(original))

    @staticmethod
    def _remove_recycle_root(recycle_root: Path) -> None:
        if recycle_root.exists():
            shutil.rmtree(recycle_root)

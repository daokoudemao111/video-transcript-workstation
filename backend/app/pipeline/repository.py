from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.paths import ensure_inside_runtime
from app.db.models import Artifact, TranscriptionTask, Video
from app.db.types import ArtifactKind
from app.media.cache import CachedArtifact
from app.pipeline.errors import PipelinePersistenceError
from app.platforms.base import VideoDescriptor
from app.tasks.repository import TaskNotFoundError


@dataclass(frozen=True, slots=True)
class PipelineTaskVideo:
    task: TranscriptionTask
    video: Video

    def reusable_descriptor(self) -> VideoDescriptor | None:
        title = (self.video.title or "").strip()
        author = (self.video.author or "").strip()
        cover_url = (self.video.cover_url or "").strip()
        if (
            not title
            or title == self.video.platform_video_id
            or not author
            or not cover_url
            or self.video.duration_seconds is None
        ):
            return None
        return VideoDescriptor(
            platform=self.video.platform,
            video_id=self.video.platform_video_id,
            url=self.video.url,
            title=title,
            author=author,
            cover_url=cover_url,
            duration_seconds=self.video.duration_seconds,
        )


class PipelineRepository:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        runtime_root: Path,
    ) -> None:
        self._session_factory = session_factory
        self._runtime_root = runtime_root.resolve()

    def load(self, task_id: int) -> PipelineTaskVideo:
        try:
            with self._session_factory() as session:
                row = session.execute(
                    select(TranscriptionTask, Video)
                    .join(Video, Video.id == TranscriptionTask.video_id)
                    .where(TranscriptionTask.id == task_id)
                ).one_or_none()
                if row is None:
                    raise TaskNotFoundError(f"Task {task_id} was not found")
                return PipelineTaskVideo(row[0], row[1])
        except TaskNotFoundError:
            raise
        except SQLAlchemyError:
            raise PipelinePersistenceError("读取任务和视频信息失败") from None

    def update_video(self, video_id: int, descriptor: VideoDescriptor) -> Video:
        try:
            with self._session_factory.begin() as session:
                video = session.get(Video, video_id)
                if video is None:
                    raise PipelinePersistenceError("视频不存在，无法更新视频信息")
                video.platform = descriptor.platform
                video.platform_video_id = descriptor.video_id
                video.url = descriptor.url
                video.title = descriptor.title
                video.author = descriptor.author
                video.cover_url = descriptor.cover_url
                video.duration_seconds = descriptor.duration_seconds
                session.flush()
                return video
        except PipelinePersistenceError:
            raise
        except SQLAlchemyError:
            raise PipelinePersistenceError("保存视频信息失败") from None

    def save_artifact(
        self,
        task_id: int,
        kind: ArtifactKind,
        artifact: CachedArtifact,
    ) -> Artifact:
        safe_path = ensure_inside_runtime(
            self._runtime_root, artifact.path, "pipeline artifact path"
        )
        if not safe_path.is_file():
            raise PipelinePersistenceError("处理完成的媒体文件不存在，未写入任务记录")
        try:
            with self._session_factory.begin() as session:
                if session.get(TranscriptionTask, task_id) is None:
                    raise TaskNotFoundError(f"Task {task_id} was not found")
                row = session.scalar(
                    select(Artifact).where(
                        Artifact.task_id == task_id,
                        Artifact.kind == kind,
                    )
                )
                if row is None:
                    row = Artifact(task_id=task_id, kind=kind, path=str(safe_path))
                    session.add(row)
                row.path = str(safe_path)
                row.size_bytes = artifact.size_bytes
                row.checksum = artifact.checksum
                row.complete = True
                session.flush()
                return row
        except (PipelinePersistenceError, TaskNotFoundError):
            raise
        except SQLAlchemyError:
            raise PipelinePersistenceError("保存媒体处理记录失败") from None

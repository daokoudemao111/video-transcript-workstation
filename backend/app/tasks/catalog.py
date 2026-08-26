from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import TranscriptionTask, Video
from app.db.types import Platform
from app.platforms.base import PlatformAdapter, VideoDescriptor
from app.platforms.errors import PlatformError, PlatformResponseError, UnsupportedPlatformError
from app.platforms.registry import PlatformAdapterRegistry
from app.tasks.repository import TaskRepository


class VideoImportService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        adapters: Iterable[PlatformAdapter],
    ) -> None:
        self._session_factory = session_factory
        self._registry = PlatformAdapterRegistry(adapters)
        self._tasks = TaskRepository(session_factory)

    def import_urls(self, urls: Sequence[str]) -> list[VideoDescriptor]:
        if not urls:
            return []
        descriptors: list[VideoDescriptor] = []
        seen: set[tuple[Platform, str]] = set()
        for raw_url in urls:
            try:
                adapter = self._registry.for_url(raw_url)
                descriptor = self._resolve_descriptor(adapter, raw_url)
                key = (descriptor.platform, descriptor.video_id)
                if key not in seen:
                    seen.add(key)
                    descriptors.append(descriptor)
            except UnsupportedPlatformError as error:
                raise ValueError("暂不支持此视频链接") from error
            except PlatformError:
                raise

        self.import_descriptors(descriptors)
        return descriptors

    @dataclass(frozen=True, slots=True)
    class ImportResult:
        created: tuple[VideoDescriptor, ...]
        existing: tuple[VideoDescriptor, ...]

    def import_descriptors(self, descriptors: Sequence[VideoDescriptor]) -> ImportResult:
        created: list[VideoDescriptor] = []
        existing: list[VideoDescriptor] = []
        with self._session_factory.begin() as session:
            for descriptor in descriptors:
                video = session.scalar(
                    select(Video).where(
                        Video.platform == descriptor.platform,
                        Video.platform_video_id == descriptor.video_id,
                    )
                )
                if video is None:
                    video = Video(
                        platform=descriptor.platform,
                        platform_video_id=descriptor.video_id,
                        title=descriptor.title,
                        author=descriptor.author,
                        url=descriptor.url,
                        cover_url=descriptor.cover_url,
                        duration_seconds=descriptor.duration_seconds,
                    )
                    session.add(video)
                    session.flush()
                    created.append(descriptor)
                else:
                    existing.append(descriptor)
                    if descriptor.cover_url and not video.cover_url:
                        video.cover_url = descriptor.cover_url
                    if descriptor.title and video.title == video.platform_video_id:
                        video.title = descriptor.title
                    if descriptor.author and not video.author:
                        video.author = descriptor.author
                    if descriptor.duration_seconds is not None and video.duration_seconds is None:
                        video.duration_seconds = descriptor.duration_seconds
                self._ensure_task(session, video.id)
        return self.ImportResult(tuple(created), tuple(existing))

    @staticmethod
    def _resolve_descriptor(adapter: PlatformAdapter, raw_url: str) -> VideoDescriptor:
        try:
            return adapter.resolve_video(raw_url)
        except PlatformResponseError as error:
            if "resolver is not configured" not in str(error):
                raise
            extract_id = getattr(adapter, "extract_video_id", None)
            if not callable(extract_id):
                raise
            normalized = adapter.normalize_url(raw_url)
            video_id = str(extract_id(normalized))
            return VideoDescriptor(
                platform=adapter.platform,
                video_id=video_id,
                url=normalized,
                title=video_id,
                author=None,
                cover_url=None,
                duration_seconds=None,
            )

    @staticmethod
    def _ensure_task(session: Session, video_id: int) -> TranscriptionTask:
        task = session.scalar(
            select(TranscriptionTask).where(TranscriptionTask.video_id == video_id)
        )
        if task is None:
            task = TranscriptionTask(video_id=video_id)
            session.add(task)
        return task

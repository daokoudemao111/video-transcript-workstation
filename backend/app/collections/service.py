from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.db.types import Platform
from app.platforms.base import VideoDescriptor
from app.platforms.collections import CollectionProvider, CollectionSummary, CollectionVideo
from app.tasks.catalog import VideoImportService


@dataclass(frozen=True, slots=True)
class CollectionImportResult:
    created: tuple[CollectionVideo, ...]
    existing: tuple[CollectionVideo, ...]


class CollectionService:
    def __init__(
        self,
        providers: Mapping[Platform, CollectionProvider],
        import_service: VideoImportService,
    ) -> None:
        self._providers = dict(providers)
        self._import_service = import_service

    def list_collections(self, platform: Platform) -> Sequence[CollectionSummary]:
        return self._provider(platform).list_collections()

    def list_videos(
        self, platform: Platform, collection_id: str, *, page: int, page_size: int
    ) -> Sequence[CollectionVideo]:
        return self._provider(platform).list_videos(
            collection_id, page=page, page_size=page_size
        )

    def import_videos(
        self, platform: Platform, videos: Sequence[CollectionVideo]
    ) -> CollectionImportResult:
        selected = [video for video in videos if video.platform is platform]
        descriptors = [
            VideoDescriptor(
                platform=video.platform,
                video_id=video.video_id,
                url=video.url,
                title=video.title,
                author=video.author,
                cover_url=video.cover_url,
                duration_seconds=video.duration_seconds,
            )
            for video in selected
        ]
        result = self._import_service.import_descriptors(descriptors)
        created_ids = {item.video_id for item in result.created}
        return CollectionImportResult(
            tuple(video for video in selected if video.video_id in created_ids),
            tuple(video for video in selected if video.video_id not in created_ids),
        )

    def _provider(self, platform: Platform) -> CollectionProvider:
        try:
            return self._providers[platform]
        except KeyError as error:
            raise ValueError(f"collection provider is unavailable for {platform.value}") from error

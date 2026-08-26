from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from app.db.types import Platform


@dataclass(frozen=True, slots=True)
class CollectionSummary:
    platform: Platform
    collection_id: str
    name: str
    count: int | None


@dataclass(frozen=True, slots=True)
class CollectionVideo:
    platform: Platform
    video_id: str
    title: str
    url: str
    cover_url: str | None
    duration_seconds: float | None
    author: str | None


class CollectionProvider(Protocol):
    platform: Platform

    def list_collections(self) -> Sequence[CollectionSummary]: ...

    def list_videos(
        self, collection_id: str, *, page: int, page_size: int
    ) -> Sequence[CollectionVideo]: ...

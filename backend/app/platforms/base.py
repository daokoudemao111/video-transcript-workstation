from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from app.db.types import Platform

CancellationCheck = Callable[[], bool]


@dataclass(frozen=True, slots=True)
class VideoDescriptor:
    platform: Platform
    video_id: str
    url: str
    title: str
    author: str | None
    cover_url: str | None
    duration_seconds: float | None


@dataclass(frozen=True, slots=True)
class SubtitleSegmentData:
    start_seconds: float
    end_seconds: float
    text: str
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class SubtitleDocument:
    language: str
    source_kind: str
    segments: tuple[SubtitleSegmentData, ...]


@dataclass(frozen=True, slots=True)
class MediaStream:
    format_id: str | None
    url: str
    extension: str | None
    has_video: bool
    has_audio: bool


@dataclass(frozen=True, slots=True)
class MediaDescriptor:
    webpage_url: str
    streams: tuple[MediaStream, ...]


class MetadataResolver(Protocol):
    def extract(
        self,
        url: str,
        *,
        cancel_requested: CancellationCheck | None = None,
    ) -> Mapping[str, Any]: ...


class SubtitleFetcher(Protocol):
    def fetch(self, url: str) -> str: ...


ShortLinkResolver = Callable[[str], str]


class PlatformAdapter(Protocol):
    platform: Platform

    def can_handle(self, url: str) -> bool: ...

    def normalize_url(self, url: str) -> str: ...

    def resolve_video(
        self,
        url: str,
        *,
        cancel_requested: CancellationCheck | None = None,
    ) -> VideoDescriptor: ...

    def fetch_subtitles(
        self,
        video: VideoDescriptor,
        *,
        cancel_requested: CancellationCheck | None = None,
    ) -> SubtitleDocument | None: ...

    def resolve_media(
        self,
        video: VideoDescriptor,
        *,
        cancel_requested: CancellationCheck | None = None,
    ) -> MediaDescriptor: ...

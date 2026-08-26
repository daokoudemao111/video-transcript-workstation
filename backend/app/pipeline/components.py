from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.asr.service import ASRService
from app.fusion.service import FusionService
from app.media.downloader import YtDlpDownloader
from app.media.ffmpeg import FfmpegProcessor
from app.platforms.registry import PlatformAdapterRegistry
from app.platforms.subtitles import SubtitleRepository


@dataclass(frozen=True, slots=True)
class PipelineComponents:
    adapters: PlatformAdapterRegistry
    subtitles: SubtitleRepository
    downloader: YtDlpDownloader
    audio: FfmpegProcessor
    asr: ASRService
    fusion: FusionService


class PipelineComponentsFactory(Protocol):
    def create(self) -> PipelineComponents: ...


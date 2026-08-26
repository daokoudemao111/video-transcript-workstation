from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.optimization.types import OptimizationChapter


@dataclass(frozen=True, slots=True)
class TimelineSegmentView:
    start_ms: int
    end_ms: int
    text: str
    confidence: float | None
    source: str | None = None
    has_conflict: bool = False


@dataclass(frozen=True, slots=True)
class TranscriptConflictView:
    id: int
    start_ms: int
    end_ms: int
    platform_text: str | None
    asr_text: str | None
    selected_text: str | None
    reason: str
    status: str


@dataclass(frozen=True, slots=True)
class TranscriptView:
    text: str | None
    segments: tuple[TimelineSegmentView, ...]
    available: bool
    empty_message: str


@dataclass(frozen=True, slots=True)
class FusedTranscriptView:
    text: str | None
    segments: tuple[TimelineSegmentView, ...]
    conflicts: tuple[TranscriptConflictView, ...]
    available: bool
    empty_message: str


@dataclass(frozen=True, slots=True)
class OptimizedTranscriptView:
    summary: str | None
    chapters: tuple[OptimizationChapter, ...]
    article: str | None
    available: bool
    legacy: bool


@dataclass(frozen=True, slots=True)
class TranscriptDetail:
    task_id: int
    video_id: str
    platform: TranscriptView
    asr: TranscriptView
    fused: FusedTranscriptView
    optimized: OptimizedTranscriptView
    language: str | None
    model_info: dict[str, Any]

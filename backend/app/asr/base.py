from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.asr.types import (
    ASRRequest,
    ASRResult,
    ASRSegmentData,
    JSONScalar,
    LocalASRConfig,
)
from app.db.types import EngineMode


class ASREngine(Protocol):
    mode: EngineMode

    def transcribe(
        self,
        request: ASRRequest,
        *,
        cancel_requested: Callable[[], bool] | None = None,
        upload_approval_id: str | None = None,
    ) -> ASRResult: ...


@dataclass(frozen=True, slots=True)
class LocalBackendResult:
    segments: tuple[ASRSegmentData, ...]
    language: str | None
    model_info: Mapping[str, JSONScalar]


class LocalASRBackend(Protocol):
    def transcribe(
        self,
        audio_path: Path,
        config: LocalASRConfig,
        language_hint: str | None,
    ) -> LocalBackendResult: ...

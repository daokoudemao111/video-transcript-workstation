from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import SecretStr

from app.db.types import EngineMode

JSONScalar = str | int | float | bool | None


@dataclass(frozen=True, slots=True)
class ASRRequest:
    task_id: int
    video_id: int
    audio_path: Path
    language_hint: str | None = None


@dataclass(frozen=True, slots=True)
class ASRSegmentData:
    start_ms: int
    end_ms: int
    text: str
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class ASRResult:
    segments: tuple[ASRSegmentData, ...]
    full_text: str
    language: str | None
    model_name: str
    mode: EngineMode
    model_info: Mapping[str, JSONScalar]


@dataclass(frozen=True, slots=True)
class LocalASRConfig:
    model_name: str = "large-v3"
    device: str = "cuda"
    compute_type: str = "int8_float16"
    batch_size: int = 8


@dataclass(frozen=True, slots=True)
class OpenAIASRConfig:
    base_url: str
    model_name: str
    api_key: SecretStr = field(repr=False)
    timeout_seconds: float = 120.0
    max_retries: int = 2

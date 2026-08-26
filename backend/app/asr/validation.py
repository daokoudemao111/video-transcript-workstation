from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType

from app.asr.errors import ASRInputError, ASRResultError
from app.asr.types import ASRResult, ASRSegmentData, JSONScalar
from app.core.paths import ensure_inside_runtime
from app.db.types import EngineMode


def validate_audio_path(runtime_root: Path, audio_path: Path) -> Path:
    if not audio_path.is_absolute():
        raise ASRInputError("ASR audio input path must be absolute")
    try:
        safe_path = ensure_inside_runtime(runtime_root, audio_path, "ASR audio input")
    except ValueError as error:
        raise ASRInputError(str(error)) from error
    if safe_path.suffix.casefold() != ".wav":
        raise ASRInputError("ASR audio input must be a WAV file")
    if not safe_path.is_file():
        raise ASRInputError(f"ASR audio input does not exist: {safe_path}")
    return safe_path


def normalize_segments(segments: Iterable[ASRSegmentData]) -> tuple[ASRSegmentData, ...]:
    normalized: list[ASRSegmentData] = []
    for segment in segments:
        text = segment.text.strip()
        if (
            not isinstance(segment.start_ms, int)
            or isinstance(segment.start_ms, bool)
            or not isinstance(segment.end_ms, int)
            or isinstance(segment.end_ms, bool)
            or segment.start_ms < 0
            or segment.end_ms <= segment.start_ms
        ):
            raise ASRResultError("ASR segment has an invalid time range")
        if not text:
            raise ASRResultError("ASR segment text cannot be empty")
        if segment.confidence is not None and (
            not isinstance(segment.confidence, (int, float))
            or isinstance(segment.confidence, bool)
            or not math.isfinite(segment.confidence)
            or not 0 <= segment.confidence <= 1
        ):
            raise ASRResultError("ASR segment confidence must be a finite value between 0 and 1")
        normalized.append(
            ASRSegmentData(
                start_ms=segment.start_ms,
                end_ms=segment.end_ms,
                text=text,
                confidence=segment.confidence,
            )
        )
    if not normalized:
        raise ASRResultError("ASR result must contain at least one segment")
    return tuple(sorted(normalized, key=lambda item: (item.start_ms, item.end_ms)))


def build_result(
    *,
    segments: Iterable[ASRSegmentData],
    language: str | None,
    model_name: str,
    mode: EngineMode,
    model_info: Mapping[str, JSONScalar],
    full_text: str | None = None,
) -> ASRResult:
    clean_model_name = model_name.strip()
    if not clean_model_name:
        raise ASRResultError("ASR model name cannot be empty")
    raw_segments = tuple(segments)
    if raw_segments:
        normalized = normalize_segments(raw_segments)
        normalized_text = "\n".join(segment.text for segment in normalized)
        if full_text is not None and full_text.strip() != normalized_text:
            raise ASRResultError("ASR full text must match normalized segments")
    else:
        normalized = ()
        normalized_text = full_text.strip() if isinstance(full_text, str) else ""
        if not normalized_text:
            raise ASRResultError("ASR result must contain segments or full text")
    normalized_info = _validate_model_info(model_info)
    return ASRResult(
        segments=normalized,
        full_text=normalized_text,
        language=language.strip() if language and language.strip() else None,
        model_name=clean_model_name,
        mode=mode,
        model_info=MappingProxyType(normalized_info),
    )


def validate_result(result: ASRResult) -> ASRResult:
    normalized = build_result(
        segments=result.segments,
        language=result.language,
        model_name=result.model_name,
        mode=result.mode,
        model_info=result.model_info,
        full_text=result.full_text,
    )
    if result.full_text != normalized.full_text:
        raise ASRResultError("ASR full text must be derived from normalized segments")
    if normalized.segments == result.segments and dict(normalized.model_info) == dict(result.model_info):
        return result
    return normalized


def _validate_model_info(model_info: Mapping[str, JSONScalar]) -> dict[str, JSONScalar]:
    normalized: dict[str, JSONScalar] = {}
    for key, value in model_info.items():
        if not isinstance(key, str) or not isinstance(value, (str, int, float, bool, type(None))):
            raise ASRResultError("ASR model information must contain JSON scalar values")
        if isinstance(value, float) and not math.isfinite(value):
            raise ASRResultError("ASR model information must contain finite numbers")
        normalized[key] = value
    return normalized

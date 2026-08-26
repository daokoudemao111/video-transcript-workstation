from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum


class SegmentSource(str, Enum):
    PLATFORM = "platform"
    ASR = "asr"


class FusedSource(str, Enum):
    MATCHED = "matched"
    ASR_SUPPLEMENT = "asr_supplement"
    PLATFORM_SUPPLEMENT = "platform_supplement"
    CONFLICT = "conflict"


class ConflictReason(str, Enum):
    TEXT_MISMATCH = "text_mismatch"
    NUMBER_MISMATCH = "number_mismatch"
    NEGATION_MISMATCH = "negation_mismatch"
    TIME_DRIFT = "time_drift"
    PLATFORM_ONLY = "platform_only"
    LOW_CONFIDENCE_ASR_ONLY = "low_confidence_asr_only"


@dataclass(frozen=True, slots=True)
class FusionSegmentInput:
    start_ms: int
    end_ms: int
    text: str
    source: SegmentSource
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class PreparedSegment:
    original: FusionSegmentInput
    matching_text: str
    numbers: tuple[str, ...]
    negations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AlignedPair:
    platform: PreparedSegment | None
    asr: PreparedSegment | None
    score: float
    time_iou: float
    text_similarity: float


@dataclass(frozen=True, slots=True)
class FusedSegmentData:
    start_ms: int
    end_ms: int
    text: str
    source: FusedSource
    confidence: float
    has_conflict: bool


@dataclass(frozen=True, slots=True)
class ConflictData:
    start_ms: int
    end_ms: int
    platform_text: str | None
    asr_text: str | None
    reason: ConflictReason


@dataclass(frozen=True, slots=True)
class FusionResult:
    segments: tuple[FusedSegmentData, ...]
    conflicts: tuple[ConflictData, ...]
    fused_text: str
    algorithm_info: Mapping[str, str | int | float | bool | None]


@dataclass(frozen=True, slots=True)
class FusionConfig:
    min_candidate_score: float = 0.34
    agreement_similarity: float = 0.78
    duplicate_similarity: float = 0.92
    max_time_drift_ms: int = 1800
    low_asr_confidence: float = 0.55

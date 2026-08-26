from app.fusion.alignment import align_segments, deduplicate_segments, score_pair
from app.fusion.engine import FusionEngine
from app.fusion.errors import (
    FusionAlignmentError,
    FusionCancelledError,
    FusionError,
    FusionInputError,
    FusionPersistenceError,
)
from app.fusion.normalization import normalize_segments, prepare_segment
from app.fusion.repository import FusionInput, FusionRepository
from app.fusion.service import FusionService
from app.fusion.types import (
    AlignedPair,
    ConflictData,
    ConflictReason,
    FusedSegmentData,
    FusedSource,
    FusionConfig,
    FusionResult,
    FusionSegmentInput,
    PreparedSegment,
    SegmentSource,
)

__all__ = [
    "AlignedPair",
    "ConflictData",
    "ConflictReason",
    "FusedSegmentData",
    "FusedSource",
    "FusionAlignmentError",
    "FusionCancelledError",
    "FusionConfig",
    "FusionEngine",
    "FusionError",
    "FusionInput",
    "FusionInputError",
    "FusionPersistenceError",
    "FusionRepository",
    "FusionResult",
    "FusionSegmentInput",
    "FusionService",
    "PreparedSegment",
    "SegmentSource",
    "align_segments",
    "deduplicate_segments",
    "normalize_segments",
    "prepare_segment",
    "score_pair",
]

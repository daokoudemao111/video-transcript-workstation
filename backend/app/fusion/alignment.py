from __future__ import annotations

from difflib import SequenceMatcher

from app.fusion.normalization import prepare_segment
from app.fusion.types import (
    AlignedPair,
    FusionConfig,
    FusionSegmentInput,
    PreparedSegment,
)

_PLATFORM_GAP_PENALTY = 0.18
_ASR_GAP_PENALTY = 0.12


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def _time_iou(first: FusionSegmentInput, second: FusionSegmentInput) -> float:
    overlap = max(0, min(first.end_ms, second.end_ms) - max(first.start_ms, second.start_ms))
    if overlap == 0:
        return 0.0
    union = max(first.end_ms, second.end_ms) - min(first.start_ms, second.start_ms)
    return overlap / union


def _text_similarity(first: PreparedSegment, second: PreparedSegment) -> float:
    return SequenceMatcher(None, first.matching_text, second.matching_text).ratio()


def score_pair(
    platform: PreparedSegment,
    asr: PreparedSegment,
    config: FusionConfig,
) -> AlignedPair:
    time_iou = _time_iou(platform.original, asr.original)
    endpoint_distance = max(
        abs(platform.original.start_ms - asr.original.start_ms),
        abs(platform.original.end_ms - asr.original.end_ms),
    )
    distance_score = max(
        0.0, 1.0 - endpoint_distance / max(1, config.max_time_drift_ms)
    )
    text_similarity = _text_similarity(platform, asr)
    semantic_penalty = 0.0
    if platform.numbers != asr.numbers:
        semantic_penalty += 0.35
    if platform.negations != asr.negations:
        semantic_penalty += 0.35
    score = _clamp(
        0.45 * text_similarity
        + 0.35 * time_iou
        + 0.20 * distance_score
        - semantic_penalty
    )
    return AlignedPair(platform, asr, score, time_iou, text_similarity)


def deduplicate_segments(
    segments: tuple[FusionSegmentInput, ...], config: FusionConfig
) -> tuple[FusionSegmentInput, ...]:
    kept: list[FusionSegmentInput] = []
    for segment in segments:
        if not kept:
            kept.append(segment)
            continue
        previous = kept[-1]
        overlaps = min(previous.end_ms, segment.end_ms) > max(
            previous.start_ms, segment.start_ms
        )
        similarity = _text_similarity(prepare_segment(previous), prepare_segment(segment))
        if (
            previous.source is segment.source
            and overlaps
            and similarity >= config.duplicate_similarity
        ):
            previous_confidence = (
                previous.confidence if previous.confidence is not None else -1.0
            )
            segment_confidence = (
                segment.confidence if segment.confidence is not None else -1.0
            )
            if segment_confidence > previous_confidence:
                kept[-1] = segment
            continue
        kept.append(segment)
    return tuple(kept)


def _order_by_timeline(aligned: list[AlignedPair]) -> tuple[AlignedPair, ...]:
    def timeline_key(pair: AlignedPair) -> tuple[int, int]:
        segments = tuple(
            item.original for item in (pair.platform, pair.asr) if item is not None
        )
        return (
            min(segment.start_ms for segment in segments),
            max(segment.end_ms for segment in segments),
        )

    return tuple(sorted(aligned, key=timeline_key))


def align_segments(
    platform_segments: tuple[FusionSegmentInput, ...],
    asr_segments: tuple[FusionSegmentInput, ...],
    config: FusionConfig,
) -> tuple[AlignedPair, ...]:
    platform = tuple(prepare_segment(item) for item in platform_segments)
    asr = tuple(prepare_segment(item) for item in asr_segments)
    rows = len(platform) + 1
    columns = len(asr) + 1
    scores = [[float("-inf")] * columns for _ in range(rows)]
    actions: list[list[str | None]] = [[None] * columns for _ in range(rows)]
    scores[0][0] = 0.0

    for row in range(rows):
        for column in range(columns):
            if row == 0 and column == 0:
                continue
            options: list[tuple[float, str]] = []
            if row > 0 and column > 0:
                candidate = score_pair(platform[row - 1], asr[column - 1], config)
                candidate_is_pairable = (
                    candidate.score >= config.min_candidate_score
                    or (
                        candidate.time_iou >= 0.5
                        and candidate.text_similarity >= 0.45
                    )
                )
                if candidate_is_pairable:
                    options.append((scores[row - 1][column - 1] + candidate.score, "pair"))
            if column > 0:
                options.append((scores[row][column - 1] - _ASR_GAP_PENALTY, "asr"))
            if row > 0:
                options.append(
                    (scores[row - 1][column] - _PLATFORM_GAP_PENALTY, "platform")
                )
            scores[row][column], actions[row][column] = max(
                options, key=lambda option: option[0]
            )

    aligned: list[AlignedPair] = []
    row = len(platform)
    column = len(asr)
    while row > 0 or column > 0:
        action = actions[row][column]
        if action == "pair":
            aligned.append(score_pair(platform[row - 1], asr[column - 1], config))
            row -= 1
            column -= 1
        elif action == "asr":
            aligned.append(AlignedPair(None, asr[column - 1], 0.0, 0.0, 0.0))
            column -= 1
        elif action == "platform":
            aligned.append(AlignedPair(platform[row - 1], None, 0.0, 0.0, 0.0))
            row -= 1
        else:  # pragma: no cover - every reachable matrix cell has an action
            raise RuntimeError("Fusion alignment matrix is incomplete")
    aligned.reverse()
    return _order_by_timeline(aligned)

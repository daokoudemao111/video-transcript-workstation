from __future__ import annotations

from dataclasses import asdict

from app.fusion.alignment import align_segments, deduplicate_segments
from app.fusion.errors import FusionInputError
from app.fusion.normalization import normalize_segments
from app.fusion.types import (
    AlignedPair,
    ConflictData,
    ConflictReason,
    FusedSegmentData,
    FusedSource,
    FusionConfig,
    FusionResult,
    FusionSegmentInput,
    SegmentSource,
)


class FusionEngine:
    def __init__(self, config: FusionConfig | None = None) -> None:
        self.config = config or FusionConfig()

    def fuse(
        self,
        platform_segments: tuple[FusionSegmentInput, ...],
        asr_segments: tuple[FusionSegmentInput, ...],
    ) -> FusionResult:
        platform = deduplicate_segments(
            normalize_segments(platform_segments, SegmentSource.PLATFORM), self.config
        )
        asr = deduplicate_segments(
            normalize_segments(asr_segments, SegmentSource.ASR), self.config
        )
        if not asr:
            raise FusionInputError("缺少完整音频识别结果")

        fused: list[FusedSegmentData] = []
        conflicts: list[ConflictData] = []
        for pair in align_segments(platform, asr, self.config):
            segment, conflict = self._fuse_pair(pair)
            fused.append(segment)
            if conflict is not None:
                conflicts.append(conflict)

        algorithm_info: dict[str, str | int | float | bool | None] = {
            "algorithm": "ordered-dp-conservative",
            "version": 1,
            **asdict(self.config),
        }
        return FusionResult(
            segments=tuple(fused),
            conflicts=tuple(conflicts),
            fused_text="\n".join(segment.text for segment in fused),
            algorithm_info=algorithm_info,
        )

    def _fuse_pair(
        self, pair: AlignedPair
    ) -> tuple[FusedSegmentData, ConflictData | None]:
        platform = pair.platform
        asr = pair.asr
        if platform is not None and asr is not None:
            if platform.numbers != asr.numbers:
                return self._conflict(pair, ConflictReason.NUMBER_MISMATCH)
            if platform.negations != asr.negations:
                return self._conflict(pair, ConflictReason.NEGATION_MISMATCH)
            drift = max(
                abs(platform.original.start_ms - asr.original.start_ms),
                abs(platform.original.end_ms - asr.original.end_ms),
            )
            if (
                pair.text_similarity >= self.config.agreement_similarity
                and drift > self.config.max_time_drift_ms
            ):
                return self._conflict(pair, ConflictReason.TIME_DRIFT)
            if pair.text_similarity >= self.config.agreement_similarity:
                text = (
                    platform.original.text
                    if platform.matching_text == asr.matching_text
                    else asr.original.text
                )
                return (
                    FusedSegmentData(
                        start_ms=min(platform.original.start_ms, asr.original.start_ms),
                        end_ms=max(platform.original.end_ms, asr.original.end_ms),
                        text=text,
                        source=FusedSource.MATCHED,
                        confidence=pair.score,
                        has_conflict=False,
                    ),
                    None,
                )
            return self._conflict(pair, ConflictReason.TEXT_MISMATCH)

        if platform is not None:
            return self._conflict(
                pair,
                ConflictReason.PLATFORM_ONLY,
                source=FusedSource.PLATFORM_SUPPLEMENT,
            )

        assert asr is not None
        asr_confidence = asr.original.confidence
        if asr_confidence is not None and asr_confidence < self.config.low_asr_confidence:
            return self._conflict(
                pair,
                ConflictReason.LOW_CONFIDENCE_ASR_ONLY,
                source=FusedSource.ASR_SUPPLEMENT,
            )
        return (
            FusedSegmentData(
                start_ms=asr.original.start_ms,
                end_ms=asr.original.end_ms,
                text=asr.original.text,
                source=FusedSource.ASR_SUPPLEMENT,
                confidence=asr_confidence if asr_confidence is not None else 0.5,
                has_conflict=False,
            ),
            None,
        )

    @staticmethod
    def _conflict(
        pair: AlignedPair,
        reason: ConflictReason,
        *,
        source: FusedSource = FusedSource.CONFLICT,
    ) -> tuple[FusedSegmentData, ConflictData]:
        platform = pair.platform.original if pair.platform is not None else None
        asr = pair.asr.original if pair.asr is not None else None
        start_ms = min(
            segment.start_ms for segment in (platform, asr) if segment is not None
        )
        end_ms = max(
            segment.end_ms for segment in (platform, asr) if segment is not None
        )
        platform_text = platform.text if platform is not None else None
        asr_text = asr.text if asr is not None else None
        display_text = (
            "[可能存在识别冲突]\n"
            f"平台字幕：{platform_text or '无'}\n"
            f"语音识别：{asr_text or '无'}"
        )
        conflict = ConflictData(
            start_ms=start_ms,
            end_ms=end_ms,
            platform_text=platform_text,
            asr_text=asr_text,
            reason=reason,
        )
        return (
            FusedSegmentData(
                start_ms=start_ms,
                end_ms=end_ms,
                text=display_text,
                source=source,
                confidence=pair.score,
                has_conflict=True,
            ),
            conflict,
        )

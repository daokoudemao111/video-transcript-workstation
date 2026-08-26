from __future__ import annotations

import pytest
from app.fusion import (
    ConflictReason,
    FusedSource,
    FusionConfig,
    FusionEngine,
    FusionInputError,
    FusionSegmentInput,
    SegmentSource,
)


def platform_segments(
    *values: tuple[int, int, str]
) -> tuple[FusionSegmentInput, ...]:
    return tuple(
        FusionSegmentInput(start, end, text, SegmentSource.PLATFORM)
        for start, end, text in values
    )


def asr_segments(
    *values: tuple[int, int, str] | tuple[int, int, str, float]
) -> tuple[FusionSegmentInput, ...]:
    return tuple(
        FusionSegmentInput(
            value[0],
            value[1],
            value[2],
            SegmentSource.ASR,
            value[3] if len(value) == 4 else 0.9,
        )
        for value in values
    )


def test_asr_only_sentence_is_kept_as_supplement() -> None:
    result = FusionEngine().fuse(
        platform_segments((0, 800, "第一句。")),
        asr_segments((0, 800, "第一句"), (900, 1600, "遗漏补充", 0.9)),
    )

    assert [item.source for item in result.segments] == [
        FusedSource.MATCHED,
        FusedSource.ASR_SUPPLEMENT,
    ]
    assert result.conflicts == ()
    assert result.fused_text == "第一句。\n遗漏补充"


def test_uncertain_text_conflict_keeps_both_candidates() -> None:
    result = FusionEngine().fuse(
        platform_segments((0, 1000, "今天去北京")),
        asr_segments((0, 1000, "明天去上海", 0.92)),
    )

    assert result.conflicts[0].reason is ConflictReason.TEXT_MISMATCH
    assert result.conflicts[0].platform_text == "今天去北京"
    assert result.conflicts[0].asr_text == "明天去上海"
    assert result.segments[0].text == (
        "[可能存在识别冲突]\n"
        "平台字幕：今天去北京\n"
        "语音识别：明天去上海"
    )
    assert result.segments[0].source is FusedSource.CONFLICT
    assert result.segments[0].has_conflict is True


@pytest.mark.parametrize(
    ("platform_text", "asr_text", "reason"),
    [
        ("需要 12 个", "需要 20 个", ConflictReason.NUMBER_MISMATCH),
        ("今天可以提交", "今天不可以提交", ConflictReason.NEGATION_MISMATCH),
    ],
)
def test_key_semantic_differences_always_create_conflict(
    platform_text: str,
    asr_text: str,
    reason: ConflictReason,
) -> None:
    result = FusionEngine().fuse(
        platform_segments((0, 1000, platform_text)),
        asr_segments((0, 1000, asr_text, 0.95)),
    )

    assert result.conflicts[0].reason is reason


def test_multiple_key_differences_remain_one_paired_conflict() -> None:
    result = FusionEngine().fuse(
        platform_segments((0, 1000, "需要 12 个")),
        asr_segments((0, 1000, "不需要 20 个", 0.95)),
    )

    assert len(result.segments) == 1
    assert len(result.conflicts) == 1
    assert result.conflicts[0].reason is ConflictReason.NUMBER_MISMATCH
    assert result.conflicts[0].platform_text == "需要 12 个"
    assert result.conflicts[0].asr_text == "不需要 20 个"


def test_decimal_and_integer_difference_creates_number_conflict() -> None:
    result = FusionEngine().fuse(
        platform_segments((0, 1000, "价格是 1.2 元")),
        asr_segments((0, 1000, "价格是 12 元", 0.95)),
    )

    assert len(result.segments) == 1
    assert len(result.conflicts) == 1
    assert result.conflicts[0].reason is ConflictReason.NUMBER_MISMATCH


def test_unmatched_output_follows_timeline_order_across_sources() -> None:
    result = FusionEngine().fuse(
        platform_segments((10000, 10500, "较晚的平台字幕")),
        asr_segments((0, 500, "较早的语音识别", 0.9)),
    )

    assert [segment.start_ms for segment in result.segments] == [0, 10000]
    assert result.fused_text.index("较早的语音识别") < result.fused_text.index(
        "较晚的平台字幕"
    )


def test_unmatched_output_is_ordered_against_adjacent_long_pair() -> None:
    result = FusionEngine().fuse(
        platform_segments(
            (9000, 9500, "中间补充"),
            (10000, 20000, "很长的共同内容"),
        ),
        asr_segments((0, 20000, "很长的共同内容", 0.9)),
    )

    assert [segment.start_ms for segment in result.segments] == [0, 9000]
    assert result.fused_text.index("很长的共同内容") < result.fused_text.index(
        "中间补充"
    )


def test_platform_only_sentence_is_kept_and_marked_for_review() -> None:
    result = FusionEngine().fuse(
        platform_segments((0, 700, "字幕独有"), (1000, 1700, "共同内容")),
        asr_segments((1000, 1700, "共同内容", 0.9)),
    )

    assert result.conflicts[0].reason is ConflictReason.PLATFORM_ONLY
    assert result.conflicts[0].platform_text == "字幕独有"
    assert result.conflicts[0].asr_text is None
    assert result.segments[0].source is FusedSource.PLATFORM_SUPPLEMENT
    assert result.segments[0].has_conflict is True


def test_low_confidence_asr_only_sentence_is_marked_for_review() -> None:
    result = FusionEngine().fuse((), asr_segments((0, 800, "可能听错", 0.3)))

    assert result.conflicts[0].reason is ConflictReason.LOW_CONFIDENCE_ASR_ONLY
    assert result.conflicts[0].platform_text is None
    assert result.conflicts[0].asr_text == "可能听错"
    assert result.segments[0].source is FusedSource.ASR_SUPPLEMENT
    assert result.segments[0].has_conflict is True


def test_empty_platform_subtitles_still_return_complete_asr() -> None:
    result = FusionEngine().fuse(
        (),
        asr_segments((0, 800, "完整第一句", 0.9), (900, 1600, "完整第二句", 0.9)),
    )

    assert result.fused_text == "完整第一句\n完整第二句"
    assert result.conflicts == ()
    assert all(item.source is FusedSource.ASR_SUPPLEMENT for item in result.segments)


def test_empty_asr_is_rejected_instead_of_using_only_subtitles() -> None:
    with pytest.raises(FusionInputError, match="缺少完整音频识别结果"):
        FusionEngine().fuse(platform_segments((0, 800, "只有字幕")), ())


def test_similar_text_beyond_drift_tolerance_creates_time_conflict() -> None:
    result = FusionEngine(FusionConfig(max_time_drift_ms=1800)).fuse(
        platform_segments((3000, 3800, "相同内容")),
        asr_segments((0, 800, "相同内容", 0.9)),
    )

    assert result.conflicts[0].reason is ConflictReason.TIME_DRIFT


def test_algorithm_information_and_output_are_deterministic() -> None:
    engine = FusionEngine()
    platform = platform_segments((0, 800, "测试。"))
    asr = asr_segments((0, 800, "测试", 0.9))

    first = engine.fuse(platform, asr)
    second = engine.fuse(platform, asr)

    assert first == second
    assert first.algorithm_info["algorithm"] == "ordered-dp-conservative"
    assert first.algorithm_info["version"] == 1
    assert first.algorithm_info["agreement_similarity"] == 0.78

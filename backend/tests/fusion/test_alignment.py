from __future__ import annotations

from app.fusion import FusionConfig, FusionSegmentInput, SegmentSource, prepare_segment
from app.fusion.alignment import align_segments, deduplicate_segments, score_pair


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


def test_alignment_is_monotonic_under_fixed_subtitle_drift() -> None:
    platform = platform_segments((900, 1700, "第一句"), (1900, 2700, "第二句"))
    asr = asr_segments((0, 800, "第一句"), (1000, 1800, "第二句"))

    aligned = align_segments(platform, asr, FusionConfig())

    assert [
        (pair.platform.original.text, pair.asr.original.text)
        for pair in aligned
        if pair.platform is not None and pair.asr is not None
    ] == [("第一句", "第一句"), ("第二句", "第二句")]


def test_alignment_never_reuses_one_segment() -> None:
    platform = platform_segments((0, 600, "开始"), (600, 1200, "开始"))
    asr = asr_segments((0, 1200, "开始"))

    aligned = align_segments(platform, asr, FusionConfig())

    assert sum(pair.asr is not None for pair in aligned) == 1
    assert sum(pair.platform is not None for pair in aligned) == 2
    assert len(aligned) == 2


def test_adjacent_same_source_echo_is_removed_but_distinct_text_is_kept() -> None:
    asr = asr_segments(
        (0, 800, "欢迎来到频道", 0.8),
        (400, 1000, "欢迎来到频道", 0.95),
        (1100, 1800, "今天讲测试", 0.9),
    )

    deduplicated = deduplicate_segments(asr, FusionConfig())

    assert [item.text for item in deduplicated] == ["欢迎来到频道", "今天讲测试"]
    assert deduplicated[0].confidence == 0.95


def test_unmatched_segments_remain_in_source_order() -> None:
    platform = platform_segments((0, 500, "平台独有"), (2000, 2500, "共同结尾"))
    asr = asr_segments((900, 1400, "识别独有"), (2000, 2500, "共同结尾"))

    aligned = align_segments(platform, asr, FusionConfig())

    assert [
        (
            pair.platform.original.text if pair.platform else None,
            pair.asr.original.text if pair.asr else None,
        )
        for pair in aligned
    ] == [
        ("平台独有", None),
        (None, "识别独有"),
        ("共同结尾", "共同结尾"),
    ]


def test_unmatched_segments_from_both_sources_follow_timeline_order() -> None:
    aligned = align_segments(
        platform_segments((10000, 10500, "较晚的平台字幕")),
        asr_segments((0, 500, "较早的语音识别")),
        FusionConfig(),
    )

    assert [
        pair.platform.original.start_ms
        if pair.platform is not None
        else pair.asr.original.start_ms
        for pair in aligned
    ] == [0, 10000]


def test_unmatched_segment_is_ordered_against_adjacent_long_pair() -> None:
    aligned = align_segments(
        platform_segments(
            (9000, 9500, "中间补充"),
            (10000, 20000, "很长的共同内容"),
        ),
        asr_segments((0, 20000, "很长的共同内容")),
        FusionConfig(),
    )

    assert [
        min(
            item.original.start_ms
            for item in (pair.platform, pair.asr)
            if item is not None
        )
        for pair in aligned
    ] == [0, 9000]


def test_numeric_and_negation_mismatch_reduce_candidate_score() -> None:
    matching_platform = prepare_segment(platform_segments((0, 1000, "需要12个"))[0])
    matching_asr = prepare_segment(asr_segments((0, 1000, "需要12个"))[0])
    numeric_asr = prepare_segment(asr_segments((0, 1000, "需要20个"))[0])
    negated_asr = prepare_segment(asr_segments((0, 1000, "不需要12个"))[0])
    config = FusionConfig()

    matching = score_pair(matching_platform, matching_asr, config).score

    assert score_pair(matching_platform, numeric_asr, config).score < matching
    assert score_pair(matching_platform, negated_asr, config).score < matching


def test_unrelated_non_overlapping_text_is_not_forced_into_pair() -> None:
    aligned = align_segments(
        platform_segments((0, 500, "苹果")),
        asr_segments((5000, 5500, "电脑")),
        FusionConfig(),
    )

    assert len(aligned) == 2
    assert all(pair.platform is None or pair.asr is None for pair in aligned)


def test_equal_score_alignment_is_deterministic() -> None:
    platform = platform_segments((0, 600, "重复"), (600, 1200, "重复"))
    asr = asr_segments((0, 1200, "重复"))

    first = align_segments(platform, asr, FusionConfig())
    second = align_segments(platform, asr, FusionConfig())

    assert first == second

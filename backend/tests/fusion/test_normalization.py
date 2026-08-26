from __future__ import annotations

import pytest
from app.fusion import (
    FusionInputError,
    FusionSegmentInput,
    SegmentSource,
    normalize_segments,
    prepare_segment,
)


def test_matching_normalization_preserves_original_text_and_extracts_semantics() -> None:
    source = FusionSegmentInput(
        start_ms=0,
        end_ms=1200,
        text="<b>今天不买 12 个。</b>",
        source=SegmentSource.PLATFORM,
        confidence=None,
    )

    prepared = prepare_segment(source)

    assert prepared.original is source
    assert prepared.matching_text == "今天不买12个"
    assert prepared.numbers == ("12",)
    assert prepared.negations == ("不",)


def test_matching_normalization_decodes_entities_and_normalizes_latin_case() -> None:
    source = FusionSegmentInput(
        0,
        1000,
        "QWEN&nbsp;模型，不能跳过 ASR！",
        SegmentSource.ASR,
        0.95,
    )

    prepared = prepare_segment(source)

    assert source.text == "QWEN&nbsp;模型，不能跳过 ASR！"
    assert prepared.matching_text == "qwen模型不能跳过asr"
    assert prepared.negations == ("不能",)


def test_number_extraction_preserves_decimal_separator() -> None:
    source = FusionSegmentInput(
        0,
        1000,
        "价格是 1.2 元",
        SegmentSource.PLATFORM,
    )

    prepared = prepare_segment(source)

    assert prepared.numbers == ("1.2",)


def test_segments_are_trimmed_stably_sorted_and_source_checked() -> None:
    same_time_first = FusionSegmentInput(0, 800, " 第一条 ", SegmentSource.ASR, 0.9)
    later = FusionSegmentInput(1000, 1800, " 后一句 ", SegmentSource.ASR, 0.8)
    same_time_second = FusionSegmentInput(0, 800, "第二条", SegmentSource.ASR, 0.85)

    normalized = normalize_segments(
        [later, same_time_first, same_time_second], SegmentSource.ASR
    )

    assert [item.text for item in normalized] == ["第一条", "第二条", "后一句"]


@pytest.mark.parametrize(
    "segment",
    [
        FusionSegmentInput(-1, 10, "文本", SegmentSource.ASR, 0.8),
        FusionSegmentInput(10, 10, "文本", SegmentSource.ASR, 0.8),
        FusionSegmentInput(0, 10, "   ", SegmentSource.ASR, 0.8),
        FusionSegmentInput(0, 10, "文本", SegmentSource.ASR, 1.1),
        FusionSegmentInput(0, 10, "文本", SegmentSource.ASR, -0.1),
        FusionSegmentInput(0, 10, "文本", SegmentSource.PLATFORM, 0.8),
    ],
)
def test_invalid_or_wrong_source_segments_are_rejected(
    segment: FusionSegmentInput,
) -> None:
    with pytest.raises(FusionInputError):
        normalize_segments([segment], SegmentSource.ASR)

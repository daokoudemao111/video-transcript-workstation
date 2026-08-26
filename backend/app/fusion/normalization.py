from __future__ import annotations

import html
import re
from collections.abc import Iterable
from dataclasses import replace

from app.fusion.errors import FusionInputError
from app.fusion.types import FusionSegmentInput, PreparedSegment, SegmentSource

_HTML_TAG = re.compile(r"<[^>]*>")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_NEGATION = re.compile("|".join(map(re.escape, ("不能", "不会", "没有", "不是", "无需", "未", "无", "没", "别", "不"))))


def normalize_segments(
    segments: Iterable[FusionSegmentInput], expected_source: SegmentSource
) -> tuple[FusionSegmentInput, ...]:
    normalized: list[FusionSegmentInput] = []
    for index, segment in enumerate(segments):
        if segment.source is not expected_source:
            raise FusionInputError(
                f"第 {index + 1} 个段落来源应为 {expected_source.value}"
            )
        if segment.start_ms < 0 or segment.end_ms <= segment.start_ms:
            raise FusionInputError(f"第 {index + 1} 个段落时间范围无效")
        text = segment.text.strip()
        if not text:
            raise FusionInputError(f"第 {index + 1} 个段落文字为空")
        confidence = segment.confidence
        if confidence is not None and (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0.0 <= confidence <= 1.0
        ):
            raise FusionInputError(f"第 {index + 1} 个段落置信度无效")
        normalized.append(replace(segment, text=text))
    return tuple(sorted(normalized, key=lambda item: (item.start_ms, item.end_ms)))


def prepare_segment(segment: FusionSegmentInput) -> PreparedSegment:
    visible_text = _HTML_TAG.sub("", html.unescape(segment.text))
    matching_text = "".join(
        character.lower() for character in visible_text if character.isalnum()
    )
    return PreparedSegment(
        original=segment,
        matching_text=matching_text,
        numbers=tuple(_NUMBER.findall(visible_text)),
        negations=tuple(match.group(0) for match in _NEGATION.finditer(matching_text)),
    )

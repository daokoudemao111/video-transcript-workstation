from __future__ import annotations

import json
import unicodedata
from dataclasses import asdict, dataclass
from typing import Any

MAX_SERIALIZED_LENGTH = 2_000_000
_PLACEHOLDER_TEXT = frozenset({"暂无", "暂无内容", "暂无总结", "待补充", "待完善", "无", "略", "省略"})


@dataclass(frozen=True, slots=True)
class OptimizationChapter:
    start_ms: int
    end_ms: int
    title: str
    description: str


@dataclass(frozen=True, slots=True)
class OptimizationResult:
    summary: str
    chapters: tuple[OptimizationChapter, ...]
    article: str


def serialize_optimization(result: OptimizationResult) -> str:
    validate_optimization(result)
    encoded = json.dumps(
        {
            "version": 1,
            "summary": result.summary,
            "chapters": [asdict(item) for item in result.chapters],
            "article": result.article,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    if len(encoded) > MAX_SERIALIZED_LENGTH:
        raise ValueError("优化稿不能超过 2000000 个字符")
    return encoded


def parse_optimization(raw: str | None) -> tuple[OptimizationResult | None, bool]:
    if raw is None or raw == "":
        return None, False
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        if _is_placeholder_text(raw):
            return None, False
        return _legacy_result(raw), True
    if not isinstance(payload, dict) or payload.get("version") != 1:
        return _legacy_result(raw), True
    try:
        result = _result_from_payload(payload)
        validate_optimization(result)
    except (TypeError, ValueError):
        return None, False
    return result, False


def validate_optimization(result: OptimizationResult) -> None:
    if not isinstance(result, OptimizationResult):
        raise TypeError("优化稿结构无效")
    _require_text(result.summary, "优化总结")
    _require_text(result.article, "优化正文")
    if not isinstance(result.chapters, tuple):
        raise TypeError("章节必须是元组")

    previous_end = 0
    for index, chapter in enumerate(result.chapters):
        if not isinstance(chapter, OptimizationChapter):
            raise TypeError("章节结构无效")
        if type(chapter.start_ms) is not int or type(chapter.end_ms) is not int:
            raise ValueError("章节时间必须是整数")
        if chapter.start_ms < 0 or chapter.start_ms >= chapter.end_ms:
            raise ValueError("章节时间范围无效")
        if index and chapter.start_ms < previous_end:
            raise ValueError("章节必须按时间排序且不能重叠")
        _require_text(chapter.title, "章节标题")
        _require_text(chapter.description, "章节说明")
        previous_end = chapter.end_ms


def _legacy_result(raw: str) -> OptimizationResult:
    return OptimizationResult(summary="", chapters=(), article=raw)


def _result_from_payload(payload: dict[str, Any]) -> OptimizationResult:
    if set(payload) != {"version", "summary", "chapters", "article"}:
        raise ValueError("优化稿字段无效")
    chapters = payload["chapters"]
    if not isinstance(chapters, list):
        raise TypeError("章节必须是列表")
    parsed_chapters: list[OptimizationChapter] = []
    for item in chapters:
        if not isinstance(item, dict) or set(item) != {
            "start_ms",
            "end_ms",
            "title",
            "description",
        }:
            raise ValueError("章节字段无效")
        parsed_chapters.append(
            OptimizationChapter(
                start_ms=item["start_ms"],
                end_ms=item["end_ms"],
                title=item["title"],
                description=item["description"],
            )
        )
    return OptimizationResult(
        summary=payload["summary"],
        chapters=tuple(parsed_chapters),
        article=payload["article"],
    )


def _require_text(value: object, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}不能为空")
    if _is_placeholder_text(value):
        raise ValueError(f"{label}不能是占位内容")


def _is_placeholder_text(value: str) -> bool:
    meaningful = "".join(
        character for character in value.strip()
        if not unicodedata.category(character).startswith(("P", "S", "Z"))
    ).casefold()
    return not meaningful or meaningful in _PLACEHOLDER_TEXT

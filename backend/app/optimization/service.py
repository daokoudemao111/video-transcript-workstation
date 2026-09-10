from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol, TypeVar

from app.optimization.client import OptimizationError
from app.optimization.types import (
    OptimizationChapter,
    OptimizationResult,
    validate_optimization,
)
from app.transcripts.repository import TranscriptRepository
from app.transcripts.types import TimelineSegmentView

_SectionResult = TypeVar("_SectionResult")


class OptimizationClient(Protocol):
    def generate_summary(self, prompt: str) -> str: ...

    def generate_chapters(self, prompt: str) -> tuple[OptimizationChapter, ...]: ...

    def generate_article(self, prompt: str) -> str: ...


class TranscriptOptimizationService:
    def __init__(
        self,
        repository: TranscriptRepository,
        client: OptimizationClient,
        *,
        max_chunk_chars: int = 12_000,
    ) -> None:
        if max_chunk_chars <= 0:
            raise ValueError("max_chunk_chars 必须大于零")
        self._repository = repository
        self._client = client
        self._max_chunk_chars = max_chunk_chars

    def generate(self, task_id: int) -> OptimizationResult:
        source = self._repository.get_optimization_source(task_id)
        if not source.asr_text or not source.asr_text.strip() or not source.segments:
            raise OptimizationError("该任务尚无可优化的 ASR 结果")

        chunks = self._split_segments(source.segments)
        chunk_results: list[OptimizationResult] = []
        for index, chunk in enumerate(chunks, start=1):
            prompt = self._chunk_prompt(chunk, index, len(chunks))
            summary = self._generate_section(
                "摘要", index, len(chunks), self._client.generate_summary, prompt
            )
            chapters = self._generate_section(
                "章节", index, len(chunks), self._client.generate_chapters, prompt
            )
            if not chapters:
                raise OptimizationError(f"第 {index}/{len(chunks)} 块章节为空")
            article = self._generate_section(
                "正文", index, len(chunks), self._client.generate_article, prompt
            )
            chunk_results.append(
                OptimizationResult(summary=summary, chapters=chapters, article=article)
            )
        if len(chunk_results) == 1:
            result = chunk_results[0]
        else:
            try:
                summary = self._client.generate_summary(
                    self._summary_prompt([result.summary for result in chunk_results])
                )
            except OptimizationError as error:
                raise OptimizationError(f"全局摘要：{error}") from None
            result = OptimizationResult(
                summary=summary,
                chapters=tuple(
                    sorted(
                        (
                            chapter
                            for chunk_result in chunk_results
                            for chapter in chunk_result.chapters
                        ),
                        key=lambda chapter: (chapter.start_ms, chapter.end_ms),
                    )
                ),
                article="\n\n".join(chunk_result.article for chunk_result in chunk_results),
            )
        try:
            if not result.chapters:
                raise ValueError("章节不能为空")
            validate_optimization(result)
        except (TypeError, ValueError):
            raise OptimizationError("最终优化稿结构无效") from None
        return self._repository.save_optimization(task_id, result)

    @staticmethod
    def _generate_section(
        section: str,
        index: int,
        total: int,
        generate: Callable[[str], _SectionResult],
        prompt: str,
    ) -> _SectionResult:
        try:
            return generate(prompt)
        except OptimizationError as error:
            raise OptimizationError(f"第 {index}/{total} 块{section}：{error}") from None

    def _split_segments(
        self, segments: Sequence[TimelineSegmentView]
    ) -> tuple[tuple[TimelineSegmentView, ...], ...]:
        chunks: list[tuple[TimelineSegmentView, ...]] = []
        current: list[TimelineSegmentView] = []
        current_chars = 0
        for segment in segments:
            segment_chars = len(segment.text)
            if current and current_chars + segment_chars > self._max_chunk_chars:
                chunks.append(tuple(current))
                current = []
                current_chars = 0
            current.append(segment)
            current_chars += segment_chars
        if current:
            chunks.append(tuple(current))
        return tuple(chunks)

    @staticmethod
    def _chunk_prompt(
        segments: Sequence[TimelineSegmentView], index: int, total: int
    ) -> str:
        start_ms = segments[0].start_ms
        end_ms = segments[-1].end_ms
        timeline = "\n".join(
            f"[{segment.start_ms}-{segment.end_ms}] {segment.text}" for segment in segments
        )
        return (
            f"请整理以下 ASR 文字稿（第 {index}/{total} 块，绝对时间范围 "
            f"{start_ms}-{end_ms} 毫秒）。只依据这些内容生成结果：\n{timeline}"
        )

    @staticmethod
    def _summary_prompt(summaries: Sequence[str]) -> str:
        summaries = "\n".join(
            f"第 {index} 块：{summary}" for index, summary in enumerate(summaries, start=1)
        )
        return (
            "请根据以下各分块摘要生成整段视频的全局总结。\n"
            f"{summaries}"
        )

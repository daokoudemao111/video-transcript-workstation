from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from app.optimization.client import OptimizationError
from app.optimization.types import OptimizationResult, validate_optimization
from app.transcripts.repository import TranscriptRepository
from app.transcripts.types import TimelineSegmentView


class OptimizationClient(Protocol):
    def generate(self, prompt: str) -> OptimizationResult: ...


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
            try:
                chunk_results.append(
                    self._client.generate(self._chunk_prompt(chunk, index, len(chunks)))
                )
            except OptimizationError as error:
                raise OptimizationError(f"第 {index}/{len(chunks)} 块：{error}") from None
        if len(chunk_results) == 1:
            result = chunk_results[0]
        else:
            try:
                summary_result = self._client.generate(self._summary_prompt(chunk_results))
            except OptimizationError as error:
                raise OptimizationError(f"全局内容总结：{error}") from None
            result = OptimizationResult(
                summary=summary_result.summary,
                chapters=tuple(
                    chapter for chunk_result in chunk_results for chapter in chunk_result.chapters
                ),
                article="\n\n".join(chunk_result.article for chunk_result in chunk_results),
            )
        try:
            validate_optimization(result)
        except (TypeError, ValueError):
            raise OptimizationError("最终优化稿结构无效") from None
        return self._repository.save_optimization(task_id, result)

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
    def _summary_prompt(results: Sequence[OptimizationResult]) -> str:
        summaries = "\n".join(
            f"第 {index} 块：{result.summary}" for index, result in enumerate(results, start=1)
        )
        return (
            "请根据以下各分块摘要生成整段视频的全局总结。"
            "仍需返回完整 JSON；summary 填写全局总结，chapters 可为空数组，article 可填写摘要占位。\n"
            f"{summaries}"
        )

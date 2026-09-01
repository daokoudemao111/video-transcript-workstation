from __future__ import annotations

from pathlib import Path

import pytest
from app.db.base import Base
from app.db.models import (
    ASRSegment,
    SubtitleSegment,
    SubtitleSource,
    Transcript,
    TranscriptionTask,
    Video,
)
from app.db.session import create_sqlite_engine
from app.db.types import Platform
from app.optimization.client import OptimizationError
from app.optimization.service import TranscriptOptimizationService
from app.optimization.types import OptimizationChapter, OptimizationResult
from app.transcripts.repository import TranscriptRepository
from sqlalchemy.orm import sessionmaker


def seeded_repository(
    tmp_path: Path,
    *,
    segment_texts: tuple[str, ...] = (
        "第一段语音识别内容",
        "第二段语音识别内容",
        "第三段语音识别内容",
    ),
    with_asr: bool = True,
) -> tuple[TranscriptRepository, int]:
    engine = create_sqlite_engine(tmp_path / "optimization.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory.begin() as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id="BV1optimization",
            url="https://www.bilibili.com/video/BV1optimization",
        )
        session.add(video)
        session.flush()
        task = TranscriptionTask(video_id=video.id)
        session.add(task)
        session.flush()
        source = SubtitleSource(video_id=video.id, source_type="manual", language="zh")
        session.add(source)
        session.flush()
        session.add(
            SubtitleSegment(
                source_id=source.id,
                start_ms=0,
                end_ms=1000,
                text="不得发送的平台字幕",
            )
        )
        if with_asr:
            session.add_all(
                [
                    ASRSegment(
                        video_id=video.id,
                        start_ms=index * 1000,
                        end_ms=(index + 1) * 1000,
                        text=text,
                    )
                    for index, text in enumerate(segment_texts)
                ]
            )
        session.add(
            Transcript(
                video_id=video.id,
                asr_text="\n".join(segment_texts) if with_asr else None,
                fused_text="不得发送的融合稿",
            )
        )
    repository = TranscriptRepository(factory)
    repository.save_optimization(
        task.id,
        OptimizationResult(summary="旧总结", chapters=(), article="旧正文"),
    )
    return repository, task.id


class FailingClient:
    def __init__(self, message: str = "中转站暂时不可用") -> None:
        self.message = message
        self.prompts: list[str] = []

    def generate(self, prompt: str) -> OptimizationResult:
        self.prompts.append(prompt)
        raise OptimizationError(self.message)


class RecordingClient:
    def __init__(self, *, fail_final: bool = False) -> None:
        self.fail_final = fail_final
        self.prompts: list[str] = []
        self.chunk_articles: list[str] = []
        self.results: list[OptimizationResult] = []

    def generate(self, prompt: str) -> OptimizationResult:
        self.prompts.append(prompt)
        if "全局总结" in prompt:
            if self.fail_final:
                raise OptimizationError("最终总结失败")
            return OptimizationResult(summary="全局总结", chapters=(), article="摘要占位")
        index = len(self.results)
        start_ms = index * 1000
        article = f"分块正文{index + 1}"
        result = OptimizationResult(
            summary=f"分块摘要{index + 1}",
            chapters=(
                OptimizationChapter(
                    start_ms=start_ms,
                    end_ms=start_ms + 1000,
                    title=f"章节{index + 1}",
                    description=f"说明{index + 1}",
                ),
            ),
            article=article,
        )
        self.chunk_articles.append(article)
        self.results.append(result)
        return result


class NthFailingClient(RecordingClient):
    def __init__(self, fail_at: int) -> None:
        super().__init__()
        self.fail_at = fail_at

    def generate(self, prompt: str) -> OptimizationResult:
        if "全局总结" not in prompt and len(self.results) + 1 == self.fail_at:
            self.prompts.append(prompt)
            raise OptimizationError("模型未返回最终正文")
        return super().generate(prompt)


class InvalidResultClient:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate(self, prompt: str) -> OptimizationResult:
        self.prompts.append(prompt)
        return OptimizationResult(summary="", chapters=(), article="不应保存")


def test_service_uses_asr_segments_and_preserves_old_result_on_failure(
    tmp_path: Path,
) -> None:
    repository, task_id = seeded_repository(tmp_path)
    client = FailingClient()
    service = TranscriptOptimizationService(repository, client, max_chunk_chars=20)

    with pytest.raises(OptimizationError, match="中转站暂时不可用"):
        service.generate(task_id)

    assert repository.get_detail(task_id).optimized.summary == "旧总结"
    assert "第一段语音识别内容" in client.prompts[0]
    assert "[0-1000]" in client.prompts[0]
    assert "不得发送的平台字幕" not in client.prompts[0]
    assert "不得发送的融合稿" not in client.prompts[0]


def test_long_asr_is_split_on_segment_boundaries_and_merged(tmp_path: Path) -> None:
    segment_texts = ("甲" * 12, "乙" * 12, "丙" * 12)
    repository, task_id = seeded_repository(tmp_path, segment_texts=segment_texts)
    client = RecordingClient()

    result = TranscriptOptimizationService(
        repository, client, max_chunk_chars=20
    ).generate(task_id)

    assert len(client.results) == 3
    assert len(client.prompts) == 4
    chunk_prompts = client.prompts[:-1]
    for text in segment_texts:
        assert sum(text in prompt for prompt in chunk_prompts) == 1
    assert "[0-1000]" in chunk_prompts[0]
    assert "[1000-2000]" in chunk_prompts[1]
    assert "[2000-3000]" in chunk_prompts[2]
    assert result.summary == "全局总结"
    assert result.article == "\n\n".join(client.chunk_articles)
    assert result.chapters == tuple(
        chapter for chunk in client.results for chapter in chunk.chapters
    )
    assert all(summary in client.prompts[-1] for summary in ["分块摘要1", "分块摘要2", "分块摘要3"])
    assert repository.get_detail(task_id).optimized.summary == "全局总结"


def test_short_asr_makes_one_request_and_saves_complete_result(tmp_path: Path) -> None:
    repository, task_id = seeded_repository(tmp_path, segment_texts=("短内容",))
    client = RecordingClient()

    result = TranscriptOptimizationService(repository, client, max_chunk_chars=20).generate(task_id)

    assert len(client.prompts) == 1
    assert result == client.results[0]
    assert repository.get_detail(task_id).optimized.article == result.article


def test_final_summary_failure_preserves_old_result(tmp_path: Path) -> None:
    repository, task_id = seeded_repository(
        tmp_path,
        segment_texts=("甲" * 12, "乙" * 12),
    )
    client = RecordingClient(fail_final=True)

    with pytest.raises(OptimizationError, match="^全局内容总结：最终总结失败$"):
        TranscriptOptimizationService(repository, client, max_chunk_chars=20).generate(task_id)

    assert len(client.results) == 2
    assert repository.get_detail(task_id).optimized.summary == "旧总结"


def test_numbered_chunk_failure_preserves_old_result(tmp_path: Path) -> None:
    repository, task_id = seeded_repository(
        tmp_path,
        segment_texts=("甲" * 12, "乙" * 12, "丙" * 12),
    )
    client = NthFailingClient(fail_at=2)

    with pytest.raises(
        OptimizationError, match="^第 2/3 块：模型未返回最终正文$"
    ):
        TranscriptOptimizationService(
            repository, client, max_chunk_chars=20
        ).generate(task_id)

    assert len(client.prompts) == 2
    assert repository.get_detail(task_id).optimized.summary == "旧总结"


def test_default_chunk_budget_partitions_all_segments_exactly_once(
    tmp_path: Path,
) -> None:
    segment_texts = ("甲" * 7000, "乙" * 7000, "丙" * 7000)
    repository, task_id = seeded_repository(tmp_path, segment_texts=segment_texts)
    client = RecordingClient()

    TranscriptOptimizationService(repository, client).generate(task_id)

    chunk_prompts = client.prompts[:-1]
    assert len(chunk_prompts) == 3
    for text in segment_texts:
        assert sum(text in prompt for prompt in chunk_prompts) == 1


def test_invalid_three_part_result_preserves_old_result(tmp_path: Path) -> None:
    repository, task_id = seeded_repository(tmp_path, segment_texts=("短内容",))

    with pytest.raises(OptimizationError, match="^最终优化稿结构无效$"):
        TranscriptOptimizationService(repository, InvalidResultClient()).generate(task_id)

    assert repository.get_detail(task_id).optimized.summary == "旧总结"


def test_missing_asr_is_rejected_without_calling_client(tmp_path: Path) -> None:
    repository, task_id = seeded_repository(tmp_path, with_asr=False)
    client = RecordingClient()

    with pytest.raises(OptimizationError, match="该任务尚无可优化的 ASR 结果"):
        TranscriptOptimizationService(repository, client).generate(task_id)

    assert client.prompts == []

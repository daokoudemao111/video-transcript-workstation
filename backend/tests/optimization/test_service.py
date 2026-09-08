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


class RecordingClient:
    def __init__(
        self,
        *,
        fail_section: str | None = None,
        fail_chunk: int | None = None,
        fail_global_summary: bool = False,
        invalid_result: bool = False,
        empty_chapter_chunk: int | None = None,
    ) -> None:
        self.fail_section = fail_section
        self.fail_chunk = fail_chunk
        self.fail_global_summary = fail_global_summary
        self.invalid_result = invalid_result
        self.empty_chapter_chunk = empty_chapter_chunk
        self.calls: list[tuple[str, str]] = []
        self.chunk_articles: list[str] = []
        self.chunk_summaries: list[str] = []
        self.chunk_count = 0

    def generate_summary(self, prompt: str) -> str:
        self.calls.append(("summary", prompt))
        if "全局总结" in prompt:
            if self.fail_global_summary:
                raise OptimizationError("服务暂时不可用")
            return "全局总结"
        self.chunk_count += 1
        if self.fail_section == "summary" and self.chunk_count == self.fail_chunk:
            raise OptimizationError("服务暂时不可用")
        summary = "" if self.invalid_result else f"分块摘要{self.chunk_count}"
        self.chunk_summaries.append(summary)
        return summary

    def generate_chapters(self, prompt: str) -> tuple[OptimizationChapter, ...]:
        self.calls.append(("chapters", prompt))
        if self.fail_section == "chapters" and self.chunk_count == self.fail_chunk:
            raise OptimizationError("服务暂时不可用")
        if self.chunk_count == self.empty_chapter_chunk:
            return ()
        start_ms = (self.chunk_count - 1) * 1000
        return (
            OptimizationChapter(
                start_ms=start_ms,
                end_ms=start_ms + 1000,
                title=f"章节{self.chunk_count}",
                description=f"说明{self.chunk_count}",
            ),
        )

    def generate_article(self, prompt: str) -> str:
        self.calls.append(("article", prompt))
        if self.fail_section == "article" and self.chunk_count == self.fail_chunk:
            raise OptimizationError("服务暂时不可用")
        article = "" if self.invalid_result else f"分块正文{self.chunk_count}"
        self.chunk_articles.append(article)
        return article


def test_service_uses_asr_segments_and_preserves_old_result_on_failure(
    tmp_path: Path,
) -> None:
    repository, task_id = seeded_repository(tmp_path)
    client = RecordingClient(fail_section="summary", fail_chunk=1)
    service = TranscriptOptimizationService(repository, client, max_chunk_chars=20)

    with pytest.raises(OptimizationError, match="^第 1/2 块摘要：服务暂时不可用$"):
        service.generate(task_id)

    assert repository.get_detail(task_id).optimized.summary == "旧总结"
    assert "第一段语音识别内容" in client.calls[0][1]
    assert "[0-1000]" in client.calls[0][1]
    assert "不得发送的平台字幕" not in client.calls[0][1]
    assert "不得发送的融合稿" not in client.calls[0][1]


def test_long_asr_is_split_on_segment_boundaries_and_merged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    segment_texts = ("甲" * 12, "乙" * 12, "丙" * 12)
    repository, task_id = seeded_repository(tmp_path, segment_texts=segment_texts)
    client = RecordingClient()
    saved: list[OptimizationResult] = []
    original_save = repository.save_optimization

    def save_once(task_id: int, result: OptimizationResult) -> OptimizationResult:
        saved.append(result)
        return original_save(task_id, result)

    monkeypatch.setattr(repository, "save_optimization", save_once)

    result = TranscriptOptimizationService(
        repository, client, max_chunk_chars=20
    ).generate(task_id)

    assert client.chunk_count == 3
    assert len(client.calls) == 10
    chunk_prompts = [prompt for section, prompt in client.calls if section == "article"]
    for text in segment_texts:
        assert sum(text in prompt for prompt in chunk_prompts) == 1
    assert "[0-1000]" in chunk_prompts[0]
    assert "[1000-2000]" in chunk_prompts[1]
    assert "[2000-3000]" in chunk_prompts[2]
    assert result.summary == "全局总结"
    assert result.article == "\n\n".join(client.chunk_articles)
    assert [chapter.start_ms for chapter in result.chapters] == [0, 1000, 2000]
    assert all(summary in client.calls[-1][1] for summary in client.chunk_summaries)
    assert saved == [result]
    assert repository.get_detail(task_id).optimized.summary == "全局总结"


def test_short_asr_makes_one_request_and_saves_complete_result(tmp_path: Path) -> None:
    repository, task_id = seeded_repository(tmp_path, segment_texts=("短内容",))
    client = RecordingClient()

    result = TranscriptOptimizationService(repository, client, max_chunk_chars=20).generate(task_id)

    assert [section for section, _ in client.calls] == ["summary", "chapters", "article"]
    assert result.summary == "分块摘要1"
    assert repository.get_detail(task_id).optimized.article == result.article


def test_final_summary_failure_preserves_old_result(tmp_path: Path) -> None:
    repository, task_id = seeded_repository(
        tmp_path,
        segment_texts=("甲" * 12, "乙" * 12),
    )
    client = RecordingClient(fail_global_summary=True)

    with pytest.raises(OptimizationError, match="^全局摘要：服务暂时不可用$"):
        TranscriptOptimizationService(repository, client, max_chunk_chars=20).generate(task_id)

    assert client.chunk_count == 2
    assert repository.get_detail(task_id).optimized.summary == "旧总结"


def test_numbered_chunk_failure_preserves_old_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, task_id = seeded_repository(
        tmp_path,
        segment_texts=("甲" * 12, "乙" * 12, "丙" * 12),
    )
    client = RecordingClient(fail_section="article", fail_chunk=2)
    saved: list[OptimizationResult] = []
    original_save = repository.save_optimization

    def save_if_called(task_id: int, result: OptimizationResult) -> OptimizationResult:
        saved.append(result)
        return original_save(task_id, result)

    monkeypatch.setattr(repository, "save_optimization", save_if_called)

    with pytest.raises(
        OptimizationError, match="^第 2/3 块正文：服务暂时不可用$"
    ):
        TranscriptOptimizationService(
            repository, client, max_chunk_chars=20
        ).generate(task_id)

    assert [section for section, _ in client.calls] == [
        "summary",
        "chapters",
        "article",
        "summary",
        "chapters",
        "article",
    ]
    assert saved == []
    assert repository.get_detail(task_id).optimized.summary == "旧总结"


def test_default_chunk_budget_partitions_all_segments_exactly_once(
    tmp_path: Path,
) -> None:
    segment_texts = ("甲" * 7000, "乙" * 7000, "丙" * 7000)
    repository, task_id = seeded_repository(tmp_path, segment_texts=segment_texts)
    client = RecordingClient()

    TranscriptOptimizationService(repository, client).generate(task_id)

    chunk_prompts = [prompt for section, prompt in client.calls if section == "article"]
    assert len(chunk_prompts) == 3
    for text in segment_texts:
        assert sum(text in prompt for prompt in chunk_prompts) == 1


def test_invalid_three_part_result_preserves_old_result(tmp_path: Path) -> None:
    repository, task_id = seeded_repository(tmp_path, segment_texts=("短内容",))

    with pytest.raises(OptimizationError, match="^最终优化稿结构无效$"):
        TranscriptOptimizationService(repository, RecordingClient(invalid_result=True)).generate(task_id)

    assert repository.get_detail(task_id).optimized.summary == "旧总结"


def test_empty_chapters_from_client_are_not_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, task_id = seeded_repository(tmp_path, segment_texts=("短内容",))
    client = RecordingClient()
    saved: list[OptimizationResult] = []

    monkeypatch.setattr(client, "generate_chapters", lambda prompt: ())
    monkeypatch.setattr(
        repository,
        "save_optimization",
        lambda task_id, result: saved.append(result),
    )

    with pytest.raises(OptimizationError, match="^第 1/1 块章节为空$"):
        TranscriptOptimizationService(repository, client).generate(task_id)

    assert saved == []
    assert repository.get_detail(task_id).optimized.summary == "旧总结"


def test_empty_chapters_in_one_chunk_fail_before_merge_and_are_not_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, task_id = seeded_repository(
        tmp_path,
        segment_texts=("甲" * 12, "乙" * 12),
    )
    client = RecordingClient(empty_chapter_chunk=2)
    saved: list[OptimizationResult] = []

    monkeypatch.setattr(
        repository,
        "save_optimization",
        lambda task_id, result: saved.append(result),
    )

    with pytest.raises(OptimizationError, match="^第 2/2 块章节为空$"):
        TranscriptOptimizationService(
            repository, client, max_chunk_chars=20
        ).generate(task_id)

    assert [section for section, _ in client.calls] == [
        "summary",
        "chapters",
        "article",
        "summary",
        "chapters",
    ]
    assert saved == []
    assert repository.get_detail(task_id).optimized.summary == "旧总结"


def test_missing_asr_is_rejected_without_calling_client(tmp_path: Path) -> None:
    repository, task_id = seeded_repository(tmp_path, with_asr=False)
    client = RecordingClient()

    with pytest.raises(OptimizationError, match="该任务尚无可优化的 ASR 结果"):
        TranscriptOptimizationService(repository, client).generate(task_id)

    assert client.calls == []

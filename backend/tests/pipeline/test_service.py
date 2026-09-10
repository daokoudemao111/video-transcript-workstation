from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from app.db.base import Base
from app.db.models import Artifact, TranscriptionTask, Video
from app.db.session import create_sqlite_engine
from app.db.types import ArtifactKind, Platform, TaskStatus
from app.media.cache import CachedArtifact
from app.media.process import ProcessCancelledError, ProcessExecutionError
from app.pipeline.components import PipelineComponents
from app.pipeline.errors import PipelineError, PipelineUnavailableError
from app.pipeline.repository import PipelineRepository
from app.pipeline.service import TranscriptionPipeline
from app.platforms.base import VideoDescriptor
from app.platforms.errors import PlatformLoginRequiredError
from app.tasks.executor import TaskCancelled, TaskContext
from app.tasks.repository import TaskRepository
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker


class ReadyReadiness:
    def require_ready(self) -> None:
        return None


class FailingReadiness:
    def require_ready(self) -> None:
        raise PipelineUnavailableError(
            "本地语音识别尚未安装，未下载视频；安装后可重试任务"
        )


class RecordingContext:
    def __init__(self, task_id: int, *, interrupted: bool = False) -> None:
        self.task_id = task_id
        self.interrupted = interrupted
        self.checkpoints: list[tuple[str, float]] = []

    def checkpoint(self, stage: str, progress: float) -> None:
        self.checkpoints.append((stage, progress))

    def interruption_requested(self) -> bool:
        return self.interrupted


class CancellingCheckpointContext(RecordingContext):
    def __init__(self, task_id: int, cancel_at: tuple[str, float]) -> None:
        super().__init__(task_id)
        self.cancel_at = cancel_at

    def checkpoint(self, stage: str, progress: float) -> None:
        super().checkpoint(stage, progress)
        if (stage, progress) == self.cancel_at:
            raise TaskCancelled


class RecordingAdapter:
    def __init__(self, events: list[str], descriptor: VideoDescriptor) -> None:
        self.events = events
        self.descriptor = descriptor
        self.metadata_cancel_requested: object = None
        self.subtitle_cancel_requested: object = None

    def resolve_video(self, url: str, **kwargs: Any) -> VideoDescriptor:
        assert url == self.descriptor.url
        self.events.append("metadata")
        self.metadata_cancel_requested = kwargs.get("cancel_requested")
        return self.descriptor

    def fetch_subtitles(self, descriptor: VideoDescriptor, **kwargs: Any) -> None:
        assert descriptor is self.descriptor
        self.events.append("subtitles")
        self.subtitle_cancel_requested = kwargs.get("cancel_requested")


class RecordingRegistry:
    def __init__(self, events: list[str], adapter: RecordingAdapter) -> None:
        self.events = events
        self.adapter = adapter

    def for_url(self, url: str) -> RecordingAdapter:
        assert url == self.adapter.descriptor.url
        self.events.append("select:bilibili")
        return self.adapter


class RecordingSubtitles:
    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.documents: list[object | None] = []

    def capture(self, video_id: int, document: object | None) -> None:
        assert video_id > 0
        self.events.append("save_subtitles")
        self.documents.append(document)


class RecordingDownloader:
    def __init__(self, events: list[str], artifact: CachedArtifact) -> None:
        self.events = events
        self.artifact = artifact
        self.cancel_requested: object = None

    def download(self, descriptor: VideoDescriptor, **kwargs: Any) -> CachedArtifact:
        assert descriptor.video_id == "BV1xx411c7mD"
        self.events.append("download")
        self.cancel_requested = kwargs["cancel_requested"]
        return self.artifact


class RecordingAudio:
    def __init__(self, events: list[str], artifact: CachedArtifact) -> None:
        self.events = events
        self.artifact = artifact

    def extract_audio(self, *args: object, **kwargs: Any) -> CachedArtifact:
        assert args[0:2] == (Platform.BILIBILI, "BV1xx411c7mD")
        self.events.append("extract_audio")
        return self.artifact


class RecordingASR:
    def __init__(self, events: list[str], audio: Path) -> None:
        self.events = events
        self.audio = audio
        self.request: object | None = None

    def run(self, request: Any, **kwargs: Any) -> None:
        self.events.append("asr")
        self.request = request
        assert request.audio_path == self.audio


class RecordingFusion:
    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.video_id: int | None = None

    def run(self, video_id: int, **kwargs: Any) -> None:
        self.events.append("merge")
        self.video_id = video_id


class StaticFactory:
    def __init__(self, components: PipelineComponents) -> None:
        self.components = components
        self.create_calls = 0

    def create(self) -> PipelineComponents:
        self.create_calls += 1
        return self.components


def pipeline_fixture(
    tmp_path: Path,
) -> tuple[PipelineRepository, int, int, PipelineComponents, list[str], sessionmaker[Session]]:
    runtime = tmp_path / ".runtime"
    engine = create_sqlite_engine(runtime / "database" / "pipeline.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    descriptor = VideoDescriptor(
        Platform.BILIBILI,
        "BV1xx411c7mD",
        "https://www.bilibili.com/video/BV1xx411c7mD",
        "标题",
        "作者",
        None,
        30.0,
    )
    with factory.begin() as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id=descriptor.video_id,
            url=descriptor.url,
        )
        session.add(video)
        session.flush()
        task = TranscriptionTask(video_id=video.id, status=TaskStatus.PROCESSING)
        session.add(task)
        session.flush()
        task_id, video_id = task.id, video.id
    video_path = runtime / "media" / "video" / "bilibili" / "video.mp4"
    audio_path = runtime / "media" / "audio" / "bilibili" / "video.wav"
    video_path.parent.mkdir(parents=True)
    audio_path.parent.mkdir(parents=True)
    video_path.write_bytes(b"video")
    audio_path.write_bytes(b"audio")
    events: list[str] = []
    adapter = RecordingAdapter(events, descriptor)
    components = PipelineComponents(
        adapters=RecordingRegistry(events, adapter),
        subtitles=RecordingSubtitles(events),
        downloader=RecordingDownloader(events, CachedArtifact(video_path, 5, "video-sum")),
        audio=RecordingAudio(events, CachedArtifact(audio_path, 5, "audio-sum")),
        asr=RecordingASR(events, audio_path),
        fusion=RecordingFusion(events),
    )
    return PipelineRepository(factory, runtime), task_id, video_id, components, events, factory


def test_readiness_failure_stops_before_component_creation(tmp_path: Path) -> None:
    repository, task_id, _video_id, components, _events, _factory = pipeline_fixture(tmp_path)
    component_factory = StaticFactory(components)

    with pytest.raises(PipelineUnavailableError, match="未下载视频"):
        TranscriptionPipeline(repository, FailingReadiness(), component_factory)(
            RecordingContext(task_id)
        )

    assert component_factory.create_calls == 0


def test_pipeline_skips_platform_subtitles_and_fusion(tmp_path: Path) -> None:
    repository, task_id, _video_id, components, _events, _factory = pipeline_fixture(tmp_path)
    context = RecordingContext(task_id)
    components.adapters.adapter.fetch_subtitles = Mock(
        side_effect=AssertionError("subtitle fetch called")
    )
    components.fusion.run = Mock(side_effect=AssertionError("fusion called"))
    components.asr.run = Mock(wraps=components.asr.run)

    TranscriptionPipeline(repository, ReadyReadiness(), StaticFactory(components))(context)

    components.adapters.adapter.fetch_subtitles.assert_not_called()
    components.fusion.run.assert_not_called()
    components.asr.run.assert_called_once()
    assert context.checkpoints[-1] == ("asr", 0.96)


def test_pipeline_runs_audio_asr_and_saves_artifacts(tmp_path: Path) -> None:
    repository, task_id, _video_id, components, events, factory = pipeline_fixture(tmp_path)
    context = RecordingContext(task_id)

    TranscriptionPipeline(repository, ReadyReadiness(), StaticFactory(components))(context)

    assert events == ["select:bilibili", "metadata", "download", "extract_audio", "asr"]
    assert [progress for _stage, progress in context.checkpoints] == [
        0.02,
        0.02,
        0.10,
        0.10,
        0.42,
        0.42,
        0.62,
        0.96,
    ]
    assert callable(components.adapters.adapter.metadata_cancel_requested)  # type: ignore[attr-defined]
    assert callable(components.downloader.cancel_requested)  # type: ignore[attr-defined]
    with factory() as session:
        artifacts = list(session.scalars(select(Artifact).order_by(Artifact.kind)))
        assert {row.kind for row in artifacts} == {ArtifactKind.VIDEO, ArtifactKind.AUDIO}
        assert all(row.complete for row in artifacts)


def test_pipeline_marks_download_stage_before_blocking_download(tmp_path: Path) -> None:
    repository, task_id, _video_id, components, _events, _factory = pipeline_fixture(tmp_path)
    context = RecordingContext(task_id)
    original_download = components.downloader.download

    def assert_stage(*args: object, **kwargs: Any) -> CachedArtifact:
        assert context.checkpoints[-1] == ("download", 0.10)
        return original_download(*args, **kwargs)

    components.downloader.download = assert_stage  # type: ignore[method-assign]

    TranscriptionPipeline(repository, ReadyReadiness(), StaticFactory(components))(context)

    assert context.checkpoints[-1] == ("asr", 0.96)


def test_pipeline_reuses_complete_stored_metadata(tmp_path: Path) -> None:
    repository, task_id, video_id, components, events, factory = pipeline_fixture(tmp_path)
    with factory.begin() as session:
        video = session.get(Video, video_id)
        assert video is not None
        video.title = "已导入标题"
        video.author = "已导入作者"
        video.cover_url = "https://image.example.test/cover.jpg"
        video.duration_seconds = 30.0

    TranscriptionPipeline(repository, ReadyReadiness(), StaticFactory(components))(
        RecordingContext(task_id)
    )

    assert "metadata" not in events
    assert events == ["select:bilibili", "download", "extract_audio", "asr"]


def test_cancellation_after_metadata_resolution_does_not_update_video(tmp_path: Path) -> None:
    repository, task_id, video_id, components, _events, factory = pipeline_fixture(tmp_path)
    context = CancellingCheckpointContext(task_id, ("metadata", 0.02))

    with pytest.raises(TaskCancelled):
        TranscriptionPipeline(repository, ReadyReadiness(), StaticFactory(components))(context)

    with factory() as session:
        video = session.get(Video, video_id)
        assert video is not None
        assert video.title is None




def test_metadata_process_cancellation_sets_task_cancelled(tmp_path: Path) -> None:
    repository, task_id, _video_id, components, _events, factory = pipeline_fixture(tmp_path)
    tasks = TaskRepository(factory)

    def cancel(_url: str, **_kwargs: Any) -> VideoDescriptor:
        tasks.request_cancel(task_id)
        raise ProcessCancelledError("metadata cancelled")

    components.adapters.adapter.resolve_video = cancel  # type: ignore[attr-defined,method-assign]

    with pytest.raises(TaskCancelled):
        TranscriptionPipeline(repository, ReadyReadiness(), StaticFactory(components))(
            TaskContext(task_id, tasks)
        )

    assert tasks.get(task_id).status is TaskStatus.CANCELLED




@pytest.mark.parametrize(
    ("cancel_at", "kind"),
    [
        (("download", 0.10), ArtifactKind.VIDEO),
        (("extract_audio", 0.42), ArtifactKind.AUDIO),
    ],
)
def test_cancellation_after_media_stage_does_not_save_artifact(
    tmp_path: Path,
    cancel_at: tuple[str, float],
    kind: ArtifactKind,
) -> None:
    repository, task_id, _video_id, components, _events, factory = pipeline_fixture(tmp_path)
    context = CancellingCheckpointContext(task_id, cancel_at)

    with pytest.raises(TaskCancelled):
        TranscriptionPipeline(repository, ReadyReadiness(), StaticFactory(components))(context)

    with factory() as session:
        artifact = session.scalar(
            select(Artifact).where(Artifact.task_id == task_id, Artifact.kind == kind)
        )
        assert artifact is None


def test_expected_stage_failures_receive_safe_chinese_context(tmp_path: Path) -> None:
    repository, task_id, _video_id, components, _events, _factory = pipeline_fixture(tmp_path)

    def fail(_url: str, **_kwargs: Any) -> VideoDescriptor:
        raise PlatformLoginRequiredError("login cookie=secret")

    components.adapters.adapter.resolve_video = fail  # type: ignore[attr-defined,method-assign]
    with pytest.raises(PipelineError, match="获取视频信息失败.*登录") as error:
        TranscriptionPipeline(repository, ReadyReadiness(), StaticFactory(components))(
            RecordingContext(task_id)
        )
    assert "cookie=secret" not in str(error.value)


def test_process_cancellation_returns_to_checkpoint_without_later_stages(tmp_path: Path) -> None:
    repository, task_id, _video_id, components, events, _factory = pipeline_fixture(tmp_path)

    def cancel(*args: object, **kwargs: Any) -> CachedArtifact:
        assert kwargs["cancel_requested"]()
        events.append("download_cancelled")
        raise ProcessCancelledError("cancelled")

    components.downloader.download = cancel  # type: ignore[method-assign]
    context = RecordingContext(task_id, interrupted=True)

    with pytest.raises(ProcessCancelledError):
        TranscriptionPipeline(repository, ReadyReadiness(), StaticFactory(components))(context)

    assert events[-1] == "download_cancelled"
    assert "extract_audio" not in events
    assert context.checkpoints[-1] == ("download", 0.10)


def test_unexpected_failures_are_not_hidden_by_stage_conversion(tmp_path: Path) -> None:
    repository, task_id, _video_id, components, _events, _factory = pipeline_fixture(tmp_path)

    def fail(*args: object, **kwargs: Any) -> CachedArtifact:
        raise KeyError("programming error")

    components.downloader.download = fail  # type: ignore[method-assign]
    with pytest.raises(KeyError, match="programming error"):
        TranscriptionPipeline(repository, ReadyReadiness(), StaticFactory(components))(
            RecordingContext(task_id)
        )


def test_download_process_failure_is_labeled_in_chinese(tmp_path: Path) -> None:
    repository, task_id, _video_id, components, _events, _factory = pipeline_fixture(tmp_path)

    def fail(*args: object, **kwargs: Any) -> CachedArtifact:
        raise ProcessExecutionError("download media", 7, "network unavailable")

    components.downloader.download = fail  # type: ignore[method-assign]
    with pytest.raises(PipelineError, match="下载视频失败"):
        TranscriptionPipeline(repository, ReadyReadiness(), StaticFactory(components))(
            RecordingContext(task_id)
        )

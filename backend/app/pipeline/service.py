from __future__ import annotations

from typing import Protocol

from app.asr.errors import ASRCancelledError, ASRError
from app.asr.types import ASRRequest
from app.db.types import ArtifactKind
from app.media.downloader import MediaDownloadError
from app.media.ffmpeg import AudioValidationError
from app.media.process import ProcessCancelledError, ProcessExecutionError
from app.pipeline.components import PipelineComponentsFactory
from app.pipeline.errors import PipelineStageError
from app.pipeline.repository import PipelineRepository
from app.platforms.errors import PlatformError, platform_error_message


class PipelineReadinessGate(Protocol):
    def require_ready(self) -> None: ...


class PipelineTaskContext(Protocol):
    task_id: int

    def checkpoint(self, stage: str, progress: float) -> None: ...

    def interruption_requested(self) -> bool: ...


class TranscriptionPipeline:
    STAGES = (
        ("preflight", 0.02),
        ("metadata", 0.10),
        ("download", 0.42),
        ("extract_audio", 0.62),
        ("asr", 0.96),
    )

    def __init__(
        self,
        repository: PipelineRepository,
        readiness: PipelineReadinessGate,
        component_factory: PipelineComponentsFactory,
    ) -> None:
        self._repository = repository
        self._readiness = readiness
        self._component_factory = component_factory

    def __call__(self, context: PipelineTaskContext) -> None:
        self._readiness.require_ready()
        context.checkpoint("preflight", 0.02)
        components = self._component_factory.create()
        task_video = self._repository.load(context.task_id)

        try:
            adapter = components.adapters.for_url(task_video.video.url)
            descriptor = task_video.reusable_descriptor()
            if descriptor is None:
                descriptor = adapter.resolve_video(
                    task_video.video.url,
                    cancel_requested=context.interruption_requested,
                )
            context.checkpoint("metadata", 0.02)
            if task_video.reusable_descriptor() is None:
                self._repository.update_video(task_video.video.id, descriptor)
        except ProcessCancelledError:
            context.checkpoint("metadata", 0.02)
            raise
        except PlatformError as error:
            self._raise_stage("获取视频信息失败", platform_error_message(error))
        context.checkpoint("metadata", 0.10)


        try:
            media = components.downloader.download(
                descriptor,
                cancel_requested=context.interruption_requested,
            )
        except ProcessCancelledError:
            context.checkpoint("download", 0.10)
            raise
        except (MediaDownloadError, ProcessExecutionError) as error:
            self._raise_stage("下载视频失败", str(error))
        context.checkpoint("download", 0.10)
        self._repository.save_artifact(context.task_id, ArtifactKind.VIDEO, media)
        context.checkpoint("download", 0.42)

        try:
            audio = components.audio.extract_audio(
                descriptor.platform,
                descriptor.video_id,
                media.path,
                cancel_requested=context.interruption_requested,
            )
        except ProcessCancelledError:
            context.checkpoint("extract_audio", 0.42)
            raise
        except (AudioValidationError, ProcessExecutionError) as error:
            self._raise_stage("提取音频失败", str(error))
        context.checkpoint("extract_audio", 0.42)
        self._repository.save_artifact(context.task_id, ArtifactKind.AUDIO, audio)
        context.checkpoint("extract_audio", 0.62)

        try:
            components.asr.run(
                ASRRequest(
                    task_id=context.task_id,
                    video_id=task_video.video.id,
                    audio_path=audio.path,
                    language_hint="zh",
                ),
                cancel_requested=context.interruption_requested,
            )
        except ASRCancelledError:
            context.checkpoint("asr", 0.62)
            raise
        except ASRError as error:
            self._raise_stage("完整音频识别失败", str(error))
        context.checkpoint("asr", 0.96)


    @staticmethod
    def _raise_stage(stage_message: str, detail: str) -> None:
        clean_detail = detail.strip()
        message = stage_message if not clean_detail else f"{stage_message}：{clean_detail}"
        raise PipelineStageError(message) from None

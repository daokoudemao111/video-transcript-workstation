from __future__ import annotations

import importlib.util
from collections.abc import Callable
from dataclasses import dataclass

from app.core.config import Settings
from app.engine_config import EngineRuntimeConfig
from app.pipeline.errors import PipelineUnavailableError


@dataclass(frozen=True, slots=True)
class ReadinessIssue:
    code: str
    message: str


class PipelineReadiness:
    REQUIRED_MODEL_FILES = ("model.bin", "config.json", "tokenizer.json")

    def __init__(
        self,
        settings: Settings,
        *,
        engine_config: EngineRuntimeConfig | None = None,
        module_available: Callable[[str], bool] | None = None,
        enforce_runtime_drive: bool = True,
    ) -> None:
        self._settings = settings
        self._engine_config = engine_config or EngineRuntimeConfig.local()
        self._module_available = module_available or (
            lambda name: importlib.util.find_spec(name) is not None
        )
        self._enforce_runtime_drive = enforce_runtime_drive

    def check(self) -> tuple[ReadinessIssue, ...]:
        issues: list[ReadinessIssue] = []
        runtime_root = self._settings.runtime_root
        model_dir = self._settings.whisper_model_dir
        yt_dlp_path = self._settings.yt_dlp_path

        if self._enforce_runtime_drive and (
            runtime_root is None or runtime_root.drive.upper() != "E:"
        ):
            issues.append(
                ReadinessIssue(
                    "runtime_drive_invalid",
                    "项目运行目录必须位于 E 盘，已阻止处理",
                )
            )
        if self._engine_config.asr.mode == "local" and not self._module_available(
            "faster_whisper"
        ):
            issues.append(
                ReadinessIssue(
                    "asr_package_missing",
                    "本地语音识别尚未安装，未下载视频；安装后可重试任务",
                )
            )
        elif self._engine_config.asr.mode == "local" and (
            model_dir is None or any(
                not (model_dir / name).is_file() for name in self.REQUIRED_MODEL_FILES
            )
        ):
            issues.append(
                ReadinessIssue(
                    "asr_model_missing",
                    "本地 Whisper 模型尚未安装，未下载视频；安装后可重试任务",
                )
            )
        if yt_dlp_path is None or not yt_dlp_path.is_file():
            issues.append(
                ReadinessIssue(
                    "yt_dlp_missing",
                    "项目内 yt-dlp 不可用，未下载视频；修复后可重试任务",
                )
            )
        if not all(
            path is not None and path.is_file()
            for path in (self._settings.ffmpeg_path, self._settings.ffprobe_path)
        ):
            issues.append(
                ReadinessIssue(
                    "ffmpeg_missing",
                    "FFmpeg 尚未配置或文件不存在，未下载视频；修复后可重试任务",
                )
            )
        return tuple(issues)

    def require_ready(self) -> None:
        issues = self.check()
        if issues:
            raise PipelineUnavailableError(issues[0].message)

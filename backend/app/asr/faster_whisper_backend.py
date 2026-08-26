from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Protocol

from app.asr.base import LocalBackendResult
from app.asr.errors import (
    LocalASRComponentMissingError,
    LocalASRCudaError,
    LocalASRError,
    LocalASRInferenceError,
)
from app.asr.types import ASRSegmentData, LocalASRConfig
from app.core.paths import ensure_inside_runtime

_DLL_DIRECTORY_HANDLES: list[object] = []
_NVIDIA_DLL_HANDLES: list[object] = []


def _register_nvidia_dll_directories(prefix: Path) -> tuple[object, ...]:
    if os.name != "nt" or not hasattr(os, "add_dll_directory"):
        return ()
    nvidia_root = prefix / "Lib" / "site-packages" / "nvidia"
    directories = tuple(
        nvidia_root / component / "bin"
        for component in ("cublas", "cudnn", "cuda_runtime", "cuda_nvrtc")
    )
    return tuple(
        os.add_dll_directory(str(directory))
        for directory in directories
        if directory.is_dir()
    )


def _preload_nvidia_dlls(prefix: Path) -> tuple[object, ...]:
    if os.name != "nt":
        return ()
    nvidia_root = prefix / "Lib" / "site-packages" / "nvidia"
    libraries = (
        nvidia_root / "cublas" / "bin" / "cublas64_12.dll",
        nvidia_root / "cudnn" / "bin" / "cudnn64_9.dll",
    )
    return tuple(
        ctypes.WinDLL(str(library.resolve()))
        for library in libraries
        if library.is_file()
    )


class FasterWhisperSegment(Protocol):
    start: float
    end: float
    text: str


class FasterWhisperInfo(Protocol):
    language: str


class FasterWhisperPipeline(Protocol):
    def transcribe(self, **kwargs: Any) -> tuple[Iterable[FasterWhisperSegment], FasterWhisperInfo]: ...


class FasterWhisperLoader(Protocol):
    def load(
        self,
        model_path: str,
        *,
        device: str,
        compute_type: str,
        local_files_only: bool,
    ) -> FasterWhisperPipeline: ...


class ImportingFasterWhisperLoader:
    def load(
        self,
        model_path: str,
        *,
        device: str,
        compute_type: str,
        local_files_only: bool,
    ) -> FasterWhisperPipeline:
        if not _DLL_DIRECTORY_HANDLES:
            _DLL_DIRECTORY_HANDLES.extend(
                _register_nvidia_dll_directories(Path(sys.prefix))
            )
        if not _NVIDIA_DLL_HANDLES:
            _NVIDIA_DLL_HANDLES.extend(_preload_nvidia_dlls(Path(sys.prefix)))
        from faster_whisper import BatchedInferencePipeline, WhisperModel

        model = WhisperModel(
            model_path,
            device=device,
            compute_type=compute_type,
            local_files_only=local_files_only,
        )
        return BatchedInferencePipeline(model=model)


class FasterWhisperBackend:
    def __init__(
        self,
        runtime_root: Path,
        model_dir: Path,
        *,
        loader: FasterWhisperLoader | None = None,
    ) -> None:
        self._runtime_root = runtime_root.resolve()
        self._model_dir = ensure_inside_runtime(
            self._runtime_root, model_dir, "Whisper model directory"
        )
        whisper_root = (self._runtime_root / "models" / "whisper").resolve()
        try:
            self._model_dir.relative_to(whisper_root)
        except ValueError as error:
            raise ValueError(
                f"Whisper model directory is outside managed Whisper models: {self._model_dir}"
            ) from error
        self._loader = loader or ImportingFasterWhisperLoader()
        self._pipelines: dict[tuple[str, str], FasterWhisperPipeline] = {}

    def transcribe(
        self,
        audio_path: Path,
        config: LocalASRConfig,
        language_hint: str | None,
    ) -> LocalBackendResult:
        try:
            pipeline = self._get_pipeline(config)
            segments, info = pipeline.transcribe(
                audio=str(audio_path),
                batch_size=config.batch_size,
                language=language_hint,
                vad_filter=True,
            )
            mapped = tuple(
                ASRSegmentData(
                    start_ms=round(item.start * 1000),
                    end_ms=round(item.end * 1000),
                    text=item.text.strip(),
                    confidence=None,
                )
                for item in segments
                if item.text.strip()
            )
        except ModuleNotFoundError:
            raise LocalASRComponentMissingError("本地语音识别组件尚未安装") from None
        except LocalASRError:
            raise
        except Exception as error:  # noqa: BLE001 - classify the external ASR boundary
            if _is_cuda_error(error):
                raise LocalASRCudaError("本地语音识别的显卡组件或显存不可用") from None
            raise LocalASRInferenceError("本地语音识别失败") from None

        return LocalBackendResult(
            segments=mapped,
            language=getattr(info, "language", language_hint),
            model_info={"backend": "faster-whisper", "offline": True},
        )

    def _get_pipeline(self, config: LocalASRConfig) -> FasterWhisperPipeline:
        key = (config.device, config.compute_type)
        pipeline = self._pipelines.get(key)
        if pipeline is None:
            pipeline = self._loader.load(
                str(self._model_dir),
                device=config.device,
                compute_type=config.compute_type,
                local_files_only=True,
            )
            self._pipelines[key] = pipeline
        return pipeline


def _is_cuda_error(error: Exception) -> bool:
    message = str(error).casefold()
    return any(
        marker in message
        for marker in ("cuda", "cudnn", "cublas", "out of memory", "out_of_memory")
    )

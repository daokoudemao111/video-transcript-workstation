from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Protocol

from app.asr.base import LocalASRBackend
from app.asr.errors import (
    ASRCancelledError,
    ASRConfigurationError,
    LocalASRError,
    LocalASRInferenceError,
)
from app.asr.types import ASRRequest, ASRResult, LocalASRConfig
from app.asr.validation import build_result, validate_audio_path
from app.db.types import EngineMode


class GpuLock(Protocol):
    def acquire(self, timeout: float | None = None) -> AbstractContextManager[None]: ...


_LOCAL_PROFILES = {
    "off": LocalASRConfig(
        model_name="large-v3",
        device="cuda",
        compute_type="int8_float16",
        batch_size=8,
    ),
    "conservative": LocalASRConfig(
        model_name="large-v3",
        device="cuda",
        compute_type="int8_float16",
        batch_size=1,
    ),
    "medium": LocalASRConfig(
        model_name="medium",
        device="cuda",
        compute_type="int8_float16",
        batch_size=1,
    ),
    "small": LocalASRConfig(
        model_name="small",
        device="cuda",
        compute_type="int8_float16",
        batch_size=1,
    ),
}


def resolve_local_config(low_memory_level: str) -> LocalASRConfig:
    try:
        return _LOCAL_PROFILES[low_memory_level]
    except KeyError as error:
        raise ASRConfigurationError(
            f"Unknown ASR low-memory profile: {low_memory_level}"
        ) from error


class LocalASREngine:
    mode = EngineMode.LOCAL

    def __init__(
        self,
        runtime_root: Path,
        backend: LocalASRBackend,
        gpu_lock: GpuLock,
        config: LocalASRConfig,
    ) -> None:
        self.runtime_root = runtime_root.resolve()
        self.backend = backend
        self.gpu_lock = gpu_lock
        self.config = config

    def transcribe(
        self,
        request: ASRRequest,
        *,
        cancel_requested: Callable[[], bool] | None = None,
        upload_approval_id: str | None = None,
    ) -> ASRResult:
        del upload_approval_id
        audio_path = validate_audio_path(self.runtime_root, request.audio_path)
        cancellation_check = cancel_requested or (lambda: False)
        self._checkpoint(cancellation_check)

        while True:
            self._checkpoint(cancellation_check)
            lock_context = self.gpu_lock.acquire(timeout=0.1)
            try:
                lock_context.__enter__()
            except TimeoutError:
                continue
            break

        try:
            self._checkpoint(cancellation_check)
            try:
                backend_result = self.backend.transcribe(
                    audio_path, self.config, request.language_hint
                )
            except LocalASRError:
                raise
            except Exception:  # noqa: BLE001 - backend boundaries must be safely classified
                raise LocalASRInferenceError(
                    f"Local ASR model {self.config.model_name} inference failed"
                ) from None
        finally:
            lock_context.__exit__(None, None, None)

        self._checkpoint(cancellation_check)
        model_info = dict(backend_result.model_info)
        model_info.update(
            {
                "device": self.config.device,
                "compute_type": self.config.compute_type,
                "batch_size": self.config.batch_size,
            }
        )
        return build_result(
            segments=backend_result.segments,
            language=backend_result.language,
            model_name=self.config.model_name,
            mode=self.mode,
            model_info=model_info,
        )

    @staticmethod
    def _checkpoint(cancellation_check: Callable[[], bool]) -> None:
        if cancellation_check():
            raise ASRCancelledError("Local ASR was cancelled")

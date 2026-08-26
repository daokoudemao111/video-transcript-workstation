from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from app.asr.base import LocalBackendResult
from app.asr.errors import (
    ASRCancelledError,
    ASRConfigurationError,
    LocalASRComponentMissingError,
    LocalASRCudaError,
    LocalASRError,
    LocalASRInferenceError,
)
from app.asr.local import LocalASREngine, resolve_local_config
from app.asr.types import ASRRequest, ASRSegmentData, LocalASRConfig
from app.db.types import EngineMode


class TrackingGpuLock:
    def __init__(self) -> None:
        self.held = False
        self.entries = 0

    @contextmanager
    def acquire(self, timeout: float | None = None) -> Iterator[None]:
        self.entries += 1
        self.held = True
        try:
            yield
        finally:
            self.held = False


class RecordingBackend:
    def __init__(
        self,
        callback: Callable[[Path, LocalASRConfig, str | None], None] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.callback = callback
        self.error = error
        self.calls: list[tuple[Path, LocalASRConfig, str | None]] = []

    def transcribe(
        self,
        audio_path: Path,
        config: LocalASRConfig,
        language_hint: str | None,
    ) -> LocalBackendResult:
        self.calls.append((audio_path, config, language_hint))
        if self.callback:
            self.callback(audio_path, config, language_hint)
        if self.error:
            raise self.error
        return LocalBackendResult(
            segments=(ASRSegmentData(0, 900, "完整音频测试", 0.92),),
            language="zh",
            model_info={"backend": "offline-fake"},
        )


def make_request(tmp_path: Path) -> tuple[Path, ASRRequest]:
    runtime = tmp_path / ".runtime"
    audio = runtime / "media" / "audio" / "bilibili" / "BV1.wav"
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"complete audio bytes")
    return runtime, ASRRequest(task_id=5, video_id=2, audio_path=audio, language_hint="zh")


def test_default_and_low_memory_profiles_are_explicit() -> None:
    assert resolve_local_config("off") == LocalASRConfig(
        model_name="large-v3",
        device="cuda",
        compute_type="int8_float16",
        batch_size=8,
    )
    conservative = resolve_local_config("conservative")
    assert conservative.model_name == "large-v3"
    assert conservative.batch_size == 1
    assert resolve_local_config("medium").model_name == "medium"
    assert resolve_local_config("small").model_name == "small"
    with pytest.raises(ASRConfigurationError, match="low-memory"):
        resolve_local_config("unknown")


def test_local_engine_passes_complete_audio_path_under_gpu_lock(tmp_path: Path) -> None:
    runtime, request = make_request(tmp_path)
    lock = TrackingGpuLock()
    observed: list[tuple[Path, bool]] = []
    backend = RecordingBackend(lambda path, _config, _language: observed.append((path, lock.held)))

    result = LocalASREngine(runtime, backend, lock, resolve_local_config("off")).transcribe(
        request
    )

    assert observed == [(request.audio_path.resolve(), True)]
    assert result.full_text == "完整音频测试"
    assert result.mode is EngineMode.LOCAL
    assert result.model_info == {
        "backend": "offline-fake",
        "device": "cuda",
        "compute_type": "int8_float16",
        "batch_size": 8,
    }
    assert lock.held is False


def test_local_engine_can_cancel_while_waiting_for_gpu(tmp_path: Path) -> None:
    runtime, request = make_request(tmp_path)
    checks = 0

    class BusyGpuLock:
        @contextmanager
        def acquire(self, timeout: float | None = None) -> Iterator[None]:
            raise TimeoutError("busy")
            yield

    def cancellation_requested() -> bool:
        nonlocal checks
        checks += 1
        return checks >= 3

    backend = RecordingBackend()
    with pytest.raises(ASRCancelledError, match="cancelled"):
        LocalASREngine(runtime, backend, BusyGpuLock(), resolve_local_config("off")).transcribe(
            request, cancel_requested=cancellation_requested
        )
    assert backend.calls == []


def test_local_engine_checks_cancellation_after_backend_returns(tmp_path: Path) -> None:
    runtime, request = make_request(tmp_path)
    backend_finished = False

    def mark_finished(_path: Path, _config: LocalASRConfig, _language: str | None) -> None:
        nonlocal backend_finished
        backend_finished = True

    with pytest.raises(ASRCancelledError):
        LocalASREngine(
            runtime,
            RecordingBackend(mark_finished),
            TrackingGpuLock(),
            resolve_local_config("off"),
        ).transcribe(request, cancel_requested=lambda: backend_finished)


def test_local_backend_failure_has_clear_model_context(tmp_path: Path) -> None:
    runtime, request = make_request(tmp_path)
    backend = RecordingBackend(error=RuntimeError("decoder unavailable"))

    with pytest.raises(LocalASRError) as captured:
        LocalASREngine(runtime, backend, TrackingGpuLock(), resolve_local_config("off")).transcribe(
            request
        )

    message = str(captured.value)
    assert "large-v3" in message
    assert "inference failed" in message
    assert "decoder unavailable" not in message
    assert "complete audio bytes" not in message
    assert captured.value.__cause__ is None


@pytest.mark.parametrize(
    "classified_error",
    [
        LocalASRComponentMissingError("Local ASR component is not installed"),
        LocalASRCudaError("CUDA out of memory"),
    ],
)
def test_local_engine_preserves_safe_classified_errors(
    tmp_path: Path, classified_error: LocalASRError
) -> None:
    runtime, request = make_request(tmp_path)

    with pytest.raises(type(classified_error), match=str(classified_error)):
        LocalASREngine(
            runtime,
            RecordingBackend(error=classified_error),
            TrackingGpuLock(),
            resolve_local_config("off"),
        ).transcribe(request)

    assert issubclass(LocalASRInferenceError, LocalASRError)

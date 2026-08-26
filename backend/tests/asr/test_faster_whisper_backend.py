from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from app.asr.errors import (
    LocalASRComponentMissingError,
    LocalASRCudaError,
    LocalASRInferenceError,
)
from app.asr.faster_whisper_backend import (
    FasterWhisperBackend,
    _preload_nvidia_dlls,
    _register_nvidia_dll_directories,
)
from app.asr.types import LocalASRConfig


@dataclass(frozen=True)
class FakeSegment:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class FakeInfo:
    language: str


class RecordingPipeline:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def transcribe(self, **kwargs: Any) -> tuple[list[FakeSegment], FakeInfo]:
        self.calls.append(kwargs)
        return (
            [
                FakeSegment(0.125, 1.75, " 第一句 "),
                FakeSegment(1.751, 3.004, "第二句"),
            ],
            FakeInfo(language="zh"),
        )


class RecordingLoader:
    def __init__(self, pipeline: RecordingPipeline | None = None) -> None:
        self.pipeline = pipeline or RecordingPipeline()
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def load(self, model_path: str, **kwargs: Any) -> RecordingPipeline:
        self.calls.append((model_path, kwargs))
        return self.pipeline


class FailingLoader:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def load(self, model_path: str, **kwargs: Any) -> RecordingPipeline:
        del model_path, kwargs
        raise self.error


def local_config() -> LocalASRConfig:
    return LocalASRConfig(
        model_name="large-v3",
        device="cuda",
        compute_type="int8_float16",
        batch_size=8,
    )


def runtime_fixture(tmp_path: Path) -> tuple[Path, Path, Path]:
    runtime = tmp_path / ".runtime"
    model_dir = runtime / "models" / "whisper" / "large-v3"
    model_dir.mkdir(parents=True)
    audio = runtime / "media" / "audio" / "sample.wav"
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"audio")
    return runtime, model_dir, audio


def test_windows_loader_registers_project_nvidia_dll_directories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = []
    for component in ("cublas", "cudnn", "cuda_runtime", "cuda_nvrtc"):
        directory = tmp_path / "Lib" / "site-packages" / "nvidia" / component / "bin"
        directory.mkdir(parents=True)
        expected.append(str(directory))
    registered: list[str] = []

    monkeypatch.setattr(
        "app.asr.faster_whisper_backend.os.add_dll_directory",
        lambda path: registered.append(path) or object(),
    )

    handles = _register_nvidia_dll_directories(tmp_path)

    assert registered == expected
    assert len(handles) == 4


def test_windows_loader_preloads_cuda_libraries_by_absolute_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = [
        tmp_path
        / "Lib"
        / "site-packages"
        / "nvidia"
        / component
        / "bin"
        / name
        for component, name in (
            ("cublas", "cublas64_12.dll"),
            ("cudnn", "cudnn64_9.dll"),
        )
    ]
    for path in expected:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    loaded: list[str] = []

    monkeypatch.setattr(
        "app.asr.faster_whisper_backend.ctypes.WinDLL",
        lambda path: loaded.append(path) or object(),
    )

    handles = _preload_nvidia_dlls(tmp_path)

    assert loaded == [str(path.resolve()) for path in expected]
    assert len(handles) == 2


def test_backend_uses_only_explicit_local_model_and_batched_arguments(tmp_path: Path) -> None:
    runtime, model_dir, audio = runtime_fixture(tmp_path)
    loader = RecordingLoader()
    backend = FasterWhisperBackend(runtime, model_dir, loader=loader)

    result = backend.transcribe(audio, local_config(), "zh")

    assert loader.calls == [
        (
            str(model_dir.resolve()),
            {
                "device": "cuda",
                "compute_type": "int8_float16",
                "local_files_only": True,
            },
        )
    ]
    assert loader.pipeline.calls == [
        {
            "audio": str(audio),
            "batch_size": 8,
            "language": "zh",
            "vad_filter": True,
        }
    ]
    assert [(item.start_ms, item.end_ms, item.text) for item in result.segments] == [
        (125, 1750, "第一句"),
        (1751, 3004, "第二句"),
    ]
    assert result.language == "zh"
    assert result.model_info == {"backend": "faster-whisper", "offline": True}


@pytest.mark.parametrize("location", ["outside", "wrong-runtime-folder"])
def test_backend_rejects_model_outside_managed_whisper_directory(
    tmp_path: Path, location: str
) -> None:
    runtime = tmp_path / ".runtime"
    model_dir = (
        tmp_path / "models" / "large-v3"
        if location == "outside"
        else runtime / "models" / "other" / "large-v3"
    )
    model_dir.mkdir(parents=True)

    with pytest.raises(ValueError, match="Whisper model directory"):
        FasterWhisperBackend(runtime, model_dir, loader=RecordingLoader())


def test_backend_maps_missing_component_to_safe_chinese_error(tmp_path: Path) -> None:
    runtime, model_dir, audio = runtime_fixture(tmp_path)
    backend = FasterWhisperBackend(
        runtime, model_dir, loader=FailingLoader(ModuleNotFoundError("faster_whisper"))
    )

    with pytest.raises(LocalASRComponentMissingError, match="本地语音识别组件尚未安装") as error:
        backend.transcribe(audio, local_config(), None)

    assert error.value.__cause__ is None
    assert "faster_whisper" not in str(error.value)


@pytest.mark.parametrize(
    "raw_error",
    [
        RuntimeError("CUDA driver initialization failed: private details"),
        RuntimeError("cuDNN failed: private details"),
        RuntimeError("cuBLAS error: private details"),
        RuntimeError("CUDA out of memory: private details"),
    ],
)
def test_backend_classifies_cuda_failures_without_exposing_details(
    tmp_path: Path, raw_error: Exception
) -> None:
    runtime, model_dir, audio = runtime_fixture(tmp_path)
    backend = FasterWhisperBackend(runtime, model_dir, loader=FailingLoader(raw_error))

    with pytest.raises(LocalASRCudaError, match="显卡") as error:
        backend.transcribe(audio, local_config(), "zh")

    assert error.value.__cause__ is None
    assert "private details" not in str(error.value)


def test_backend_maps_other_failures_without_exposing_details(tmp_path: Path) -> None:
    runtime, model_dir, audio = runtime_fixture(tmp_path)
    backend = FasterWhisperBackend(
        runtime, model_dir, loader=FailingLoader(RuntimeError("secret decoder failure"))
    )

    with pytest.raises(LocalASRInferenceError, match="识别失败") as error:
        backend.transcribe(audio, local_config(), "zh")

    assert type(error.value) is LocalASRInferenceError
    assert error.value.__cause__ is None
    assert "secret decoder failure" not in str(error.value)


def test_backend_reuses_loaded_pipeline_for_same_device_configuration(tmp_path: Path) -> None:
    runtime, model_dir, audio = runtime_fixture(tmp_path)
    loader = RecordingLoader()
    backend = FasterWhisperBackend(runtime, model_dir, loader=loader)

    backend.transcribe(audio, local_config(), "zh")
    backend.transcribe(audio, local_config(), "en")

    assert len(loader.calls) == 1
    assert len(loader.pipeline.calls) == 2

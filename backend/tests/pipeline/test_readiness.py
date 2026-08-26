from __future__ import annotations

from pathlib import Path

import pytest
from app.core.config import Settings
from app.engine_config import EngineRuntimeChoice, EngineRuntimeConfig
from app.pipeline import PipelineReadiness, PipelineUnavailableError


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        project_root=tmp_path,
        ffmpeg_path=tmp_path / "tools" / "ffmpeg.exe",
        ffprobe_path=tmp_path / "tools" / "ffprobe.exe",
    )


def make_ready(settings: Settings) -> None:
    assert settings.whisper_model_dir is not None
    assert settings.yt_dlp_path is not None
    assert settings.ffmpeg_path is not None
    assert settings.ffprobe_path is not None
    settings.whisper_model_dir.mkdir(parents=True)
    for name in PipelineReadiness.REQUIRED_MODEL_FILES:
        (settings.whisper_model_dir / name).write_bytes(b"fixture")
    for path in (
        settings.yt_dlp_path,
        settings.ffmpeg_path,
        settings.ffprobe_path,
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")


def test_missing_asr_is_reported_before_media_tools(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    readiness = PipelineReadiness(
        settings,
        module_available=lambda _name: False,
        enforce_runtime_drive=False,
    )

    issues = readiness.check()

    assert issues[0].code == "asr_package_missing"
    with pytest.raises(PipelineUnavailableError, match="未下载视频"):
        readiness.require_ready()


def test_missing_model_is_reported_before_media_tools(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)

    issues = PipelineReadiness(
        settings,
        module_available=lambda name: name == "faster_whisper",
        enforce_runtime_drive=False,
    ).check()

    assert issues[0].code == "asr_model_missing"


def test_api_asr_does_not_require_local_package_or_model(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    for path in (settings.yt_dlp_path, settings.ffmpeg_path, settings.ffprobe_path):
        assert path is not None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    engines = EngineRuntimeConfig(
        asr=EngineRuntimeChoice(
            "api",
            base_url="https://api.example/v1",
            model="whisper-1",
            allow_upload=True,
        ),
        llm=EngineRuntimeChoice("local"),
    )

    issues = PipelineReadiness(
        settings,
        engine_config=engines,
        module_available=lambda _name: False,
        enforce_runtime_drive=False,
    ).check()

    assert issues == ()


def test_complete_local_runtime_is_ready(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    make_ready(settings)

    issues = PipelineReadiness(
        settings,
        module_available=lambda name: name == "faster_whisper",
        enforce_runtime_drive=False,
    ).check()

    assert issues == ()


def test_readiness_check_creates_no_files(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    before = tuple(sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*")))

    PipelineReadiness(
        settings,
        module_available=lambda _name: False,
        enforce_runtime_drive=False,
    ).check()

    after = tuple(sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*")))
    assert after == before


def test_issue_messages_do_not_expose_cache_paths(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)

    issues = PipelineReadiness(
        settings,
        module_available=lambda _name: False,
        enforce_runtime_drive=False,
    ).check()

    assert issues
    assert all("C:\\" not in issue.message for issue in issues)
    assert all(str(settings.runtime_root) not in issue.message for issue in issues)

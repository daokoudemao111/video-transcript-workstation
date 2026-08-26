from pathlib import Path

import pytest
from app.core.config import Settings


def test_default_paths_live_under_project_runtime(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path)

    assert settings.runtime_root == tmp_path / ".runtime"
    assert settings.database_path == tmp_path / ".runtime" / "database" / "app.db"
    assert settings.video_dir == tmp_path / ".runtime" / "media" / "video"
    assert settings.audio_dir == tmp_path / ".runtime" / "media" / "audio"
    assert settings.exports_dir == tmp_path / ".runtime" / "exports"
    assert settings.whisper_model_name == "large-v3"
    assert settings.whisper_model_dir == (
        tmp_path / ".runtime" / "models" / "whisper" / "large-v3"
    )
    assert settings.yt_dlp_path == tmp_path / ".venv" / "Scripts" / "yt-dlp.exe"
    assert settings.task_max_workers == 2


def test_managed_path_outside_runtime_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="outside managed runtime root"):
        Settings(project_root=tmp_path, database_path=Path("C:/unsafe/app.db"))


def test_external_runtime_root_is_accepted_and_owns_all_large_paths(
    tmp_path: Path,
) -> None:
    runtime_root = tmp_path.parent / "selected-data" / ".runtime"

    settings = Settings(project_root=tmp_path, runtime_root=runtime_root)

    assert settings.runtime_root == runtime_root.resolve()
    assert settings.database_path == runtime_root.resolve() / "database" / "app.db"
    assert settings.video_dir == runtime_root.resolve() / "media" / "video"
    assert settings.whisper_model_dir == (
        runtime_root.resolve() / "models" / "whisper" / "large-v3"
    )


def test_whisper_model_path_outside_runtime_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="outside managed runtime root"):
        Settings(
            project_root=tmp_path,
            whisper_model_dir=Path("C:/unsafe/whisper/large-v3"),
        )


@pytest.mark.parametrize("workers", [0, 9])
def test_task_worker_limit_is_validated(tmp_path: Path, workers: int) -> None:
    with pytest.raises(ValueError):
        Settings(project_root=tmp_path, task_max_workers=workers)


def test_api_keys_are_masked_in_repr_and_dump(tmp_path: Path) -> None:
    secret = "sk-local-secret-value"
    settings = Settings(project_root=tmp_path, asr_api_key=secret)

    assert secret not in repr(settings)
    assert settings.model_dump()["asr_api_key"] != secret


def test_external_ffmpeg_paths_can_be_configured_without_copying_tools(tmp_path: Path) -> None:
    ffmpeg = tmp_path / "external" / "ffmpeg.exe"
    ffprobe = tmp_path / "external" / "ffprobe.exe"

    settings = Settings(project_root=tmp_path, ffmpeg_path=ffmpeg, ffprobe_path=ffprobe)

    assert settings.ffmpeg_path == ffmpeg.resolve()
    assert settings.ffprobe_path == ffprobe.resolve()

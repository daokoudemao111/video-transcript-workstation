from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_serializer, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.paths import ensure_inside_runtime, validate_runtime_root


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VTW_",
        env_file=".env",
        extra="ignore",
        frozen=True,
    )

    project_root: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[3]
    )
    runtime_root: Path | None = None
    database_path: Path | None = None
    video_dir: Path | None = None
    audio_dir: Path | None = None
    exports_dir: Path | None = None
    ffmpeg_path: Path | None = None
    ffprobe_path: Path | None = None
    yt_dlp_path: Path | None = None
    whisper_model_name: str = "large-v3"
    whisper_model_dir: Path | None = None
    task_max_workers: int = Field(default=2, ge=1, le=8)
    asr_api_key: SecretStr | None = Field(default=None, repr=False)
    llm_api_key: SecretStr | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def resolve_managed_paths(self) -> Settings:
        project_root = self.project_root.resolve()
        runtime_root = validate_runtime_root(self.runtime_root or project_root / ".runtime")
        defaults = {
            "database_path": runtime_root / "database" / "app.db",
            "video_dir": runtime_root / "media" / "video",
            "audio_dir": runtime_root / "media" / "audio",
            "exports_dir": runtime_root / "exports",
            "whisper_model_dir": (
                runtime_root / "models" / "whisper" / self.whisper_model_name
            ),
        }
        object.__setattr__(self, "project_root", project_root)
        object.__setattr__(self, "runtime_root", runtime_root)
        for name, default in defaults.items():
            value = getattr(self, name) or default
            safe = ensure_inside_runtime(runtime_root, value, name)
            object.__setattr__(self, name, safe)
        yt_dlp_path = self.yt_dlp_path or (
            project_root / ".venv" / "Scripts" / "yt-dlp.exe"
        )
        if not yt_dlp_path.is_absolute():
            yt_dlp_path = project_root / yt_dlp_path
        yt_dlp_path = yt_dlp_path.absolute()
        try:
            yt_dlp_path.relative_to(project_root)
        except ValueError as error:
            raise ValueError(
                f"yt_dlp_path is outside project root: {yt_dlp_path}"
            ) from error
        object.__setattr__(self, "yt_dlp_path", yt_dlp_path)
        for name in ("ffmpeg_path", "ffprobe_path"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, value.resolve())
        return self

    @field_serializer("asr_api_key", "llm_api_key")
    def serialize_secret(self, value: SecretStr | None) -> str | None:
        return None if value is None else "**********"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

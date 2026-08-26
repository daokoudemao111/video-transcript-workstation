from __future__ import annotations

from pathlib import Path

from app.asr.volcengine import VolcengineASREngine
from app.core.config import Settings
from app.db.base import Base
from app.db.session import create_sqlite_engine
from app.db.types import Platform
from app.engine_config import EngineRuntimeChoice, EngineRuntimeConfig
from app.pipeline.assembly import DefaultPipelineComponentsFactory
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker


class RecordingRunner:
    def __init__(self) -> None:
        self.calls: list[object] = []

    def run(self, *args: object, **kwargs: object) -> object:
        self.calls.append((args, kwargs))
        raise AssertionError("assembly must not run an external process")


class RecordingLoader:
    def __init__(self) -> None:
        self.calls: list[object] = []

    def load(self, *args: object, **kwargs: object) -> object:
        self.calls.append((args, kwargs))
        raise AssertionError("assembly must not load the Whisper model")


class RecordingSubtitleFetcher:
    def fetch(self, url: str) -> str:
        raise AssertionError(f"assembly must not fetch a subtitle: {url}")


def ready_settings(tmp_path: Path) -> Settings:
    tools = tmp_path / ".runtime" / "ffmpeg"
    tools.mkdir(parents=True)
    ffmpeg = tools / "ffmpeg.exe"
    ffprobe = tools / "ffprobe.exe"
    yt_dlp = tmp_path / ".venv" / "Scripts" / "yt-dlp.exe"
    yt_dlp.parent.mkdir(parents=True)
    for path in (ffmpeg, ffprobe, yt_dlp):
        path.write_bytes(b"test tool")
    return Settings(
        project_root=tmp_path,
        ffmpeg_path=ffmpeg,
        ffprobe_path=ffprobe,
        yt_dlp_path=yt_dlp,
    )


def database_factory(settings: Settings) -> sessionmaker[Session]:
    engine = create_sqlite_engine(settings.database_path)
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


def test_default_factory_constructor_has_no_runtime_side_effects(tmp_path: Path) -> None:
    settings = ready_settings(tmp_path)
    runner = RecordingRunner()
    loader = RecordingLoader()

    DefaultPipelineComponentsFactory(
        settings,
        database_factory(settings),
        process_runner=runner,
        faster_whisper_loader=loader,
        subtitle_fetcher=RecordingSubtitleFetcher(),
    )

    assert runner.calls == []
    assert loader.calls == []


def test_create_assembles_explicit_local_services_without_loading_model(tmp_path: Path) -> None:
    settings = ready_settings(tmp_path)
    runner = RecordingRunner()
    loader = RecordingLoader()

    components = DefaultPipelineComponentsFactory(
        settings,
        database_factory(settings),
        process_runner=runner,
        faster_whisper_loader=loader,
        subtitle_fetcher=RecordingSubtitleFetcher(),
    ).create()

    assert components.asr.allow_api_fallback is False
    assert components.asr.fallback is None
    assert components.downloader.cache.runtime_root == settings.runtime_root
    assert components.audio.cache.runtime_root == settings.runtime_root
    assert runner.calls == []
    assert loader.calls == []


def test_create_wires_platform_cookie_provider_into_media_services(tmp_path: Path) -> None:
    settings = ready_settings(tmp_path)
    cookie_provider = lambda _platform: (
        {"name": "session", "value": "secret", "domain": ".douyin.com"},
    )

    components = DefaultPipelineComponentsFactory(
        settings,
        database_factory(settings),
        process_runner=RecordingRunner(),
        faster_whisper_loader=RecordingLoader(),
        subtitle_fetcher=RecordingSubtitleFetcher(),
        cookie_provider=cookie_provider,
    ).create()

    assert components.downloader.cookie_provider is cookie_provider
    assert components.downloader.cookie_provider(Platform.DOUYIN)[0]["name"] == "session"


def test_create_uses_remote_asr_without_loading_local_model(tmp_path: Path) -> None:
    settings = ready_settings(tmp_path)
    engines = EngineRuntimeConfig(
        asr=EngineRuntimeChoice(
            "api",
            base_url="https://api.example/v1",
            model="whisper-1",
            api_key=SecretStr("secret"),
            allow_upload=True,
        ),
        llm=EngineRuntimeChoice("local"),
    )

    components = DefaultPipelineComponentsFactory(
        settings,
        database_factory(settings),
        process_runner=RecordingRunner(),
        faster_whisper_loader=RecordingLoader(),
        subtitle_fetcher=RecordingSubtitleFetcher(),
        engine_config=engines,
    ).create()

    assert components.asr.primary.mode.value == "openai_compatible"
    assert components.asr.upload_approval_issuer is not None


def test_create_uses_volcengine_asr_without_loading_local_model(tmp_path: Path) -> None:
    settings = ready_settings(tmp_path)
    engines = EngineRuntimeConfig(
        asr=EngineRuntimeChoice(
            "api",
            provider="volcengine",
            app_id="5722013751",
            resource_id="volc.seedasr.auc",
            api_key=SecretStr("access-token"),
            allow_upload=True,
        ),
        llm=EngineRuntimeChoice("local"),
    )

    components = DefaultPipelineComponentsFactory(
        settings,
        database_factory(settings),
        process_runner=RecordingRunner(),
        faster_whisper_loader=RecordingLoader(),
        subtitle_fetcher=RecordingSubtitleFetcher(),
        engine_config=engines,
    ).create()

    assert isinstance(components.asr.primary, VolcengineASREngine)
    assert components.asr.upload_approval_issuer is not None

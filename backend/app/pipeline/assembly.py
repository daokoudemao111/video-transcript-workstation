from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session, sessionmaker

from app.asr.approval import UploadApprovalGate
from app.asr.base import LocalASRBackend
from app.asr.faster_whisper_backend import FasterWhisperBackend, FasterWhisperLoader
from app.asr.local import LocalASREngine, resolve_local_config
from app.asr.remote import OpenAICompatibleASREngine
from app.asr.repository import ASRRepository
from app.asr.service import ASRService
from app.asr.types import ASRRequest, OpenAIASRConfig
from app.asr.volcengine import create_volcengine_engine
from app.core.config import Settings
from app.db.types import Platform
from app.engine_config import EngineRuntimeConfig
from app.fusion.engine import FusionEngine
from app.fusion.repository import FusionRepository
from app.fusion.service import FusionService
from app.media.cache import MediaCache
from app.media.downloader import YtDlpDownloader
from app.media.ffmpeg import FfmpegProcessor
from app.media.process import ProcessRunner
from app.pipeline.components import PipelineComponents
from app.platforms.base import ShortLinkResolver, SubtitleFetcher
from app.platforms.bilibili import (
    AuthenticatedBilibiliSubtitleResolver,
    BilibiliAdapter,
)
from app.platforms.cookies import PlatformCookieProvider
from app.platforms.douyin import DouyinAdapter
from app.platforms.douyin_recovery import DouyinRecoveringResolver
from app.platforms.registry import PlatformAdapterRegistry
from app.platforms.runtime import PublicSubtitleFetcher, YtDlpMetadataResolver
from app.platforms.security import resolve_public_short_url
from app.platforms.subtitles import SubtitleRepository
from app.tasks.gpu_lock import GpuExclusiveLock


class DefaultPipelineComponentsFactory:
    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        *,
        process_runner: ProcessRunner | None = None,
        faster_whisper_loader: FasterWhisperLoader | None = None,
        subtitle_fetcher: SubtitleFetcher | None = None,
        short_link_resolver: ShortLinkResolver = resolve_public_short_url,
        cookie_provider: PlatformCookieProvider | None = None,
        engine_config: EngineRuntimeConfig | None = None,
        refresh_douyin_session: Callable[[], None] | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._runner = process_runner or ProcessRunner()
        self._loader = faster_whisper_loader
        self._subtitle_fetcher = subtitle_fetcher
        self._short_link_resolver = short_link_resolver
        self._cookie_provider = cookie_provider
        self._refresh_douyin_session = refresh_douyin_session
        self._engine_config = engine_config or EngineRuntimeConfig.local()
        self._gpu_lock = GpuExclusiveLock()
        self._components: PipelineComponents | None = None
        self._lock = Lock()

    def create(self) -> PipelineComponents:
        with self._lock:
            if self._components is None:
                self._components = self._create_components()
            return self._components

    def _create_components(self) -> PipelineComponents:
        runtime_root = self._required_path(self._settings.runtime_root, "runtime root")
        yt_dlp = self._required_path(self._settings.yt_dlp_path, "yt-dlp")
        ffmpeg = self._required_path(self._settings.ffmpeg_path, "FFmpeg")
        ffprobe = self._required_path(self._settings.ffprobe_path, "FFprobe")
        subtitles = self._subtitle_fetcher or PublicSubtitleFetcher()
        resolver = YtDlpMetadataResolver(
            yt_dlp,
            runtime_root,
            self._runner,
            cookie_provider=self._cookies_for_url if self._cookie_provider else None,
        )
        bilibili_subtitle_resolver = (
            AuthenticatedBilibiliSubtitleResolver(
                lambda: self._cookie_provider(Platform.BILIBILI)
            )
            if self._cookie_provider is not None
            else None
        )
        adapters = PlatformAdapterRegistry(
            [
                BilibiliAdapter(
                    resolver,
                    subtitles,
                    self._short_link_resolver,
                    bilibili_subtitle_resolver,
                ),
                DouyinAdapter(
                    DouyinRecoveringResolver(resolver, self._refresh_douyin_session),
                    subtitles, self._short_link_resolver,
                ),
            ]
        )
        cache = MediaCache(runtime_root)
        asr_service = self._create_asr_service(runtime_root)
        return PipelineComponents(
            adapters=adapters,
            subtitles=SubtitleRepository(self._session_factory),
            downloader=YtDlpDownloader(
                yt_dlp,
                ffmpeg,
                cache,
                self._runner,
                cookie_provider=self._cookie_provider,
                metadata_resolver=resolver,
                refresh_douyin_session=self._refresh_douyin_session,
            ),
            audio=FfmpegProcessor(ffmpeg, ffprobe, cache, self._runner),
            asr=asr_service,
            fusion=FusionService(
                FusionEngine(),
                FusionRepository(self._session_factory),
            ),
        )

    def _create_asr_service(self, runtime_root: Path) -> ASRService:
        choice = self._engine_config.asr
        repository = ASRRepository(self._session_factory)
        if choice.mode == "api":
            if choice.provider == "volcengine":
                if not choice.app_id or not choice.resource_id or choice.api_key is None:
                    raise ValueError("Volcengine ASR configuration is incomplete")
                gate = UploadApprovalGate()
                engine = create_volcengine_engine(
                    runtime_root,
                    choice.app_id,
                    choice.api_key,
                    choice.resource_id,
                    gate,
                    httpx.Client(),
                )

                def issue(request: ASRRequest) -> str:
                    digest = hashlib.sha256(request.audio_path.read_bytes()).hexdigest()
                    return gate.issue(
                        task_id=request.task_id,
                        audio_checksum=digest,
                        base_url=engine.config.submit_endpoint,
                        model_name=choice.resource_id or "",
                        approved=choice.allow_upload,
                    )

                return ASRService(engine, repository, upload_approval_issuer=issue)

            if not choice.base_url or not choice.model or choice.api_key is None:
                raise ValueError("Remote ASR configuration is incomplete")
            gate = UploadApprovalGate()
            engine = OpenAICompatibleASREngine(
                runtime_root,
                OpenAIASRConfig(choice.base_url, choice.model, choice.api_key),
                gate,
                httpx.Client(),
            )

            def issue(request: ASRRequest) -> str:
                digest = hashlib.sha256(request.audio_path.read_bytes()).hexdigest()
                return gate.issue(
                    task_id=request.task_id,
                    audio_checksum=digest,
                    base_url=choice.base_url or "",
                    model_name=choice.model or "",
                    approved=choice.allow_upload,
                )

            return ASRService(engine, repository, upload_approval_issuer=issue)

        model_dir = self._required_path(self._settings.whisper_model_dir, "Whisper model")
        backend: LocalASRBackend = FasterWhisperBackend(
            runtime_root,
            model_dir,
            loader=self._loader,
        )
        local_engine = LocalASREngine(
            runtime_root,
            backend,
            self._gpu_lock,
            resolve_local_config("off"),
        )
        return ASRService(local_engine, repository)

    @staticmethod
    def _required_path(value: Path | None, label: str) -> Path:
        if value is None:
            raise ValueError(f"{label} is not configured")
        return value

    def _cookies_for_url(self, url: str) -> object:
        if self._cookie_provider is None:
            return ()
        host = (urlsplit(url).hostname or "").lower()
        if host == "bilibili.com" or host.endswith(".bilibili.com"):
            return self._cookie_provider(Platform.BILIBILI)
        if host in {"douyin.com", "iesdouyin.com"} or host.endswith(
            (".douyin.com", ".iesdouyin.com")
        ):
            return self._cookie_provider(Platform.DOUYIN)
        return ()

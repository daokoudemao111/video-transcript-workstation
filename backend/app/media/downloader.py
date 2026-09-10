from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from app.db.types import Platform
from app.media.cache import CachedArtifact, CacheLockCancelledError, MediaCache
from app.media.douyin_download import DouyinDownloadError, download_douyin
from app.media.process import ProcessCancelledError, ProcessInactivityError, ProcessRunner
from app.platforms.base import VideoDescriptor
from app.platforms.cookies import (
    PlatformCookieProvider,
    sensitive_cookie_values,
    temporary_cookie_file,
)
from app.platforms.runtime import YtDlpMetadataResolver


class MediaDownloadError(RuntimeError):
    pass


_VIDEO_CACHE_METADATA = {"profile": "yt-dlp-mp4-v1"}


class YtDlpDownloader:
    def __init__(
        self,
        executable: Path,
        ffmpeg_path: Path,
        cache: MediaCache,
        runner: ProcessRunner,
        cookie_provider: PlatformCookieProvider | None = None,
        metadata_resolver: YtDlpMetadataResolver | None = None,
        refresh_douyin_session: Callable[[], None] | None = None,
    ) -> None:
        self.executable = executable.resolve()
        self.ffmpeg_path = ffmpeg_path.resolve()
        if not self.executable.is_file():
            raise ValueError(f"yt-dlp executable does not exist: {self.executable}")
        if not self.ffmpeg_path.is_file():
            raise ValueError(f"FFmpeg executable does not exist: {self.ffmpeg_path}")
        self.cache = cache
        self.runner = runner
        self.cookie_provider = cookie_provider
        self.metadata_resolver = metadata_resolver
        self.refresh_douyin_session = refresh_douyin_session

    def download(
        self,
        video: VideoDescriptor,
        *,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> CachedArtifact:
        target = self.cache.video_path(video.platform, video.video_id, "mp4")
        try:
            with self.cache.artifact_lock(
                target, cancel_requested=cancel_requested
            ):
                return self._download_locked(video, target, cancel_requested)
        except CacheLockCancelledError as error:
            raise ProcessCancelledError(
                f"download media for {video.video_id} was cancelled"
            ) from error

    def _download_locked(
        self,
        video: VideoDescriptor,
        target: Path,
        cancel_requested: Callable[[], bool] | None,
    ) -> CachedArtifact:
        if self.cache.is_complete(target, required_metadata=_VIDEO_CACHE_METADATA):
            return self.cache.mark_complete(target, metadata=_VIDEO_CACHE_METADATA)

        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        yt_dlp_cache = self.cache.runtime_root / "cache" / "yt-dlp"
        yt_dlp_cache.mkdir(parents=True, exist_ok=True)

        arguments = [
            str(self.executable),
            "--no-config",
            "--continue",
            "--part",
            "--newline",
            "--progress",
            "--socket-timeout",
            "15",
            "--retries",
            "3",
            "--fragment-retries",
            "3",
            "--no-playlist",
            "--cache-dir",
            str(yt_dlp_cache),
            "--ffmpeg-location",
            str(self.ffmpeg_path.parent),
            "--format",
            "bestvideo*+bestaudio/best",
            "--merge-output-format",
            "mp4",
            "--remux-video",
            "mp4",
            "--output",
            str(target),
        ]
        if video.platform is Platform.DOUYIN and self.metadata_resolver is not None:
            try:
                download_douyin(self.runner, self.metadata_resolver, self.cache.runtime_root,
                                video, arguments, cancel_requested, self.refresh_douyin_session)
            except DouyinDownloadError as error:
                raise MediaDownloadError(str(error)) from None
        else:
            self._download_url(video, arguments, cancel_requested)
        if not target.is_file() or target.stat().st_size == 0:
            raise MediaDownloadError(
                f"yt-dlp reported success but output file is missing for {video.video_id}"
            )
        return self.cache.mark_complete(target, metadata=_VIDEO_CACHE_METADATA)

    def _download_url(self, video: VideoDescriptor, arguments: list[str],
                      cancel_requested: Callable[[], bool] | None) -> None:
        cookies = tuple(self.cookie_provider(video.platform)) if self.cookie_provider else ()
        with temporary_cookie_file(self.cache.runtime_root, cookies) as cookie_file:
            if cookie_file is not None:
                arguments.extend(["--cookies", str(cookie_file)])
            arguments.append(video.url)
            for attempt in range(3):
                try:
                    self.runner.run(
                        arguments,
                        stage=f"download media for {video.video_id}",
                        cancel_requested=cancel_requested,
                        sensitive_values=[video.url, *sensitive_cookie_values(cookies)],
                        timeout_seconds=7200.0,
                        inactivity_timeout_seconds=120.0,
                    )
                    break
                except ProcessInactivityError:
                    if attempt == 2:
                        raise MediaDownloadError(
                            "视频下载连续 3 次无数据，请检查网络、登录状态或 Cookie 后重试"
                        ) from None

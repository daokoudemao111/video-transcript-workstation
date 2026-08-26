from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from app.core.paths import ensure_inside_runtime
from app.db.types import Platform
from app.media.cache import CachedArtifact, CacheLockCancelledError, MediaCache
from app.media.process import ProcessCancelledError, ProcessRunner


class AudioValidationError(RuntimeError):
    pass


_AUDIO_PROFILE = "wav-pcm-s16le-16000hz-mono-v1"


class FfmpegProcessor:
    def __init__(
        self,
        ffmpeg_path: Path,
        ffprobe_path: Path,
        cache: MediaCache,
        runner: ProcessRunner,
    ) -> None:
        self.ffmpeg_path = ffmpeg_path.resolve()
        self.ffprobe_path = ffprobe_path.resolve()
        if not self.ffmpeg_path.is_file():
            raise ValueError(f"FFmpeg executable does not exist: {self.ffmpeg_path}")
        if not self.ffprobe_path.is_file():
            raise ValueError(f"FFprobe executable does not exist: {self.ffprobe_path}")
        self.cache = cache
        self.runner = runner

    def extract_audio(
        self,
        platform: Platform,
        video_id: str,
        source: Path,
        *,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> CachedArtifact:
        safe_source = ensure_inside_runtime(
            self.cache.runtime_root, source, "FFmpeg media source"
        )
        target = self.cache.audio_path(platform, video_id)
        try:
            with self.cache.artifact_lock(
                target, cancel_requested=cancel_requested
            ):
                return self._extract_locked(
                    video_id, safe_source, target, cancel_requested
                )
        except CacheLockCancelledError as error:
            raise ProcessCancelledError(
                f"extract audio for {video_id} was cancelled"
            ) from error

    def _extract_locked(
        self,
        video_id: str,
        safe_source: Path,
        target: Path,
        cancel_requested: Callable[[], bool] | None,
    ) -> CachedArtifact:
        source_checksum = self.cache.fingerprint(safe_source).checksum
        metadata = {"profile": _AUDIO_PROFILE, "source_checksum": source_checksum}
        if self.cache.is_complete(target, required_metadata=metadata):
            return self.cache.mark_complete(target, metadata=metadata)

        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        self.runner.run(
            [
                str(self.ffmpeg_path),
                "-hide_banner",
                "-nostdin",
                "-y",
                "-i",
                str(safe_source),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(target),
            ],
            stage=f"extract audio for {video_id}",
            cancel_requested=cancel_requested,
        )
        if not target.is_file():
            raise AudioValidationError(
                f"FFmpeg reported success but audio output is missing for {video_id}"
            )
        self._validate_audio(target, video_id, cancel_requested)
        return self.cache.mark_complete(target, metadata=metadata)

    def _validate_audio(
        self,
        target: Path,
        video_id: str,
        cancel_requested: Callable[[], bool] | None,
    ) -> None:
        result = self.runner.run(
            [
                str(self.ffprobe_path),
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=sample_rate,channels,codec_name",
                "-of",
                "json",
                str(target),
            ],
            stage=f"validate audio for {video_id}",
            cancel_requested=cancel_requested,
        )
        stream = self._first_stream(result.stdout)
        if not (
            stream.get("codec_name") == "pcm_s16le"
            and str(stream.get("sample_rate")) == "16000"
            and stream.get("channels") == 1
        ):
            raise AudioValidationError(
                f"audio for {video_id} is not the required 16 kHz mono PCM format"
            )

    @staticmethod
    def _first_stream(output: str) -> Mapping[str, Any]:
        try:
            payload = json.loads(output)
            streams = payload["streams"]
            if not isinstance(streams, Sequence) or isinstance(streams, (str, bytes)):
                raise TypeError
            stream = streams[0]
            if not isinstance(stream, Mapping):
                raise TypeError
            return stream
        except (IndexError, KeyError, TypeError, json.JSONDecodeError) as error:
            raise AudioValidationError("FFprobe returned invalid audio metadata") from error

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest
from app.db.types import Platform
from app.media.cache import MediaCache
from app.media.ffmpeg import AudioValidationError, FfmpegProcessor
from app.media.process import ProcessResult


class FfmpegRecordingRunner:
    def __init__(
        self, probe_data: dict[str, object] | None = None, write_output: bool = True
    ) -> None:
        self.probe_data = probe_data or {
            "streams": [
                {"codec_name": "pcm_s16le", "sample_rate": "16000", "channels": 1}
            ]
        }
        self.write_output = write_output
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def run(self, arguments: Sequence[str], **options: object) -> ProcessResult:
        call_arguments = list(arguments)
        self.calls.append((call_arguments, options))
        if Path(call_arguments[0]).stem.lower() == "ffmpeg":
            if self.write_output:
                output = Path(call_arguments[-1])
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"standard audio")
            return ProcessResult(stdout="", stderr="", exit_code=0)
        return ProcessResult(stdout=json.dumps(self.probe_data), stderr="", exit_code=0)


def make_tools(tmp_path: Path) -> tuple[Path, Path]:
    ffmpeg = tmp_path / "external tools" / "ffmpeg.exe"
    ffprobe = tmp_path / "external tools" / "ffprobe.exe"
    ffmpeg.parent.mkdir(parents=True)
    ffmpeg.write_bytes(b"test tool")
    ffprobe.write_bytes(b"test tool")
    return ffmpeg, ffprobe


def make_source(cache: MediaCache) -> Path:
    source = cache.video_path(Platform.BILIBILI, "BV1xx411c7mD", "mp4")
    source.parent.mkdir(parents=True)
    source.write_bytes(b"source media")
    return source


def test_ffmpeg_extracts_16khz_mono_pcm_and_validates_with_ffprobe(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")
    source = make_source(cache)
    ffmpeg, ffprobe = make_tools(tmp_path)
    runner = FfmpegRecordingRunner()
    processor = FfmpegProcessor(ffmpeg, ffprobe, cache, runner)

    artifact = processor.extract_audio(Platform.BILIBILI, "BV1xx411c7mD", source)

    target = cache.audio_path(Platform.BILIBILI, "BV1xx411c7mD")
    convert_arguments, _ = runner.calls[0]
    probe_arguments, _ = runner.calls[1]
    assert artifact.path == target
    assert cache.is_complete(target) is True
    assert convert_arguments[convert_arguments.index("-ac") + 1] == "1"
    assert convert_arguments[convert_arguments.index("-ar") + 1] == "16000"
    assert convert_arguments[convert_arguments.index("-c:a") + 1] == "pcm_s16le"
    assert convert_arguments[-1] == str(target)
    assert probe_arguments[0] == str(ffprobe.resolve())
    assert probe_arguments[-1] == str(target)


def test_ffmpeg_reuses_verified_audio_without_running_tools(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")
    source = make_source(cache)
    ffmpeg, ffprobe = make_tools(tmp_path)
    initial_runner = FfmpegRecordingRunner()
    expected = FfmpegProcessor(ffmpeg, ffprobe, cache, initial_runner).extract_audio(
        Platform.BILIBILI, "BV1xx411c7mD", source
    )
    runner = FfmpegRecordingRunner()

    assert FfmpegProcessor(ffmpeg, ffprobe, cache, runner).extract_audio(
        Platform.BILIBILI, "BV1xx411c7mD", source
    ) == expected
    assert runner.calls == []


def test_ffmpeg_does_not_reuse_audio_when_source_media_changes(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")
    source = make_source(cache)
    ffmpeg, ffprobe = make_tools(tmp_path)
    FfmpegProcessor(ffmpeg, ffprobe, cache, FfmpegRecordingRunner()).extract_audio(
        Platform.BILIBILI, "BV1xx411c7mD", source
    )
    source.write_bytes(b"changed source media")
    runner = FfmpegRecordingRunner()

    FfmpegProcessor(ffmpeg, ffprobe, cache, runner).extract_audio(
        Platform.BILIBILI, "BV1xx411c7mD", source
    )

    assert len(runner.calls) == 2


def test_ffmpeg_does_not_reuse_unprofiled_marked_bytes(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")
    source = make_source(cache)
    target = cache.audio_path(Platform.BILIBILI, "BV1xx411c7mD")
    target.parent.mkdir(parents=True)
    target.write_bytes(b"not validated audio")
    cache.mark_complete(target)
    ffmpeg, ffprobe = make_tools(tmp_path)
    runner = FfmpegRecordingRunner()

    FfmpegProcessor(ffmpeg, ffprobe, cache, runner).extract_audio(
        Platform.BILIBILI, "BV1xx411c7mD", source
    )

    assert len(runner.calls) == 2


def test_ffmpeg_rejects_nonstandard_probe_result_without_marking_complete(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")
    source = make_source(cache)
    ffmpeg, ffprobe = make_tools(tmp_path)
    runner = FfmpegRecordingRunner(
        {"streams": [{"codec_name": "aac", "sample_rate": "44100", "channels": 2}]}
    )

    with pytest.raises(AudioValidationError, match="16 kHz mono PCM"):
        FfmpegProcessor(ffmpeg, ffprobe, cache, runner).extract_audio(
            Platform.BILIBILI, "BV1xx411c7mD", source
        )

    assert cache.is_complete(cache.audio_path(Platform.BILIBILI, "BV1xx411c7mD")) is False


def test_ffmpeg_rejects_source_outside_runtime(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"outside")
    ffmpeg, ffprobe = make_tools(tmp_path)

    with pytest.raises(ValueError, match="outside managed runtime root"):
        FfmpegProcessor(ffmpeg, ffprobe, cache, FfmpegRecordingRunner()).extract_audio(
            Platform.BILIBILI, "BV1xx411c7mD", outside
        )


def test_ffmpeg_rejects_success_without_audio_output(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")
    source = make_source(cache)
    ffmpeg, ffprobe = make_tools(tmp_path)

    with pytest.raises(AudioValidationError, match="reported success.*missing"):
        FfmpegProcessor(
            ffmpeg, ffprobe, cache, FfmpegRecordingRunner(write_output=False)
        ).extract_audio(Platform.BILIBILI, "BV1xx411c7mD", source)


def test_ffmpeg_requires_existing_tool_files(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")

    with pytest.raises(ValueError, match="FFmpeg executable does not exist"):
        FfmpegProcessor(
            tmp_path / "missing-ffmpeg.exe",
            tmp_path / "missing-ffprobe.exe",
            cache,
            FfmpegRecordingRunner(),
        )

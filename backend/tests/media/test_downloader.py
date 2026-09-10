from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from app.db.types import Platform
from app.media.cache import MediaCache
from app.media.downloader import MediaDownloadError, YtDlpDownloader
from app.media.process import (
    ProcessCancelledError,
    ProcessExecutionError,
    ProcessInactivityError,
    ProcessResult,
)
from app.platforms.base import VideoDescriptor


class RecordingRunner:
    def __init__(self, outcome: str = "success") -> None:
        self.outcome = outcome
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def run(
        self,
        arguments: Sequence[str],
        **options: object,
    ) -> ProcessResult:
        call_arguments = list(arguments)
        self.calls.append((call_arguments, options))
        output = Path(call_arguments[call_arguments.index("--output") + 1])
        output.parent.mkdir(parents=True, exist_ok=True)
        if self.outcome == "cancel":
            output.with_name(f"{output.name}.part").write_bytes(b"partial media")
            raise ProcessCancelledError("download media was cancelled")
        if self.outcome == "failure":
            raise ProcessExecutionError(str(options["stage"]), 9, "network unavailable")
        if self.outcome == "missing":
            return ProcessResult(stdout="", stderr="", exit_code=0)
        output.write_bytes(b"downloaded media")
        return ProcessResult(stdout="", stderr="", exit_code=0)


def make_video() -> VideoDescriptor:
    return VideoDescriptor(
        platform=Platform.BILIBILI,
        video_id="BV1xx411c7mD",
        url="https://www.bilibili.com/video/BV1xx411c7mD",
        title="离线测试视频",
        author="测试作者",
        cover_url=None,
        duration_seconds=12.0,
    )


def make_downloader(
    tmp_path: Path, runner: RecordingRunner
) -> tuple[YtDlpDownloader, MediaCache]:
    executable = tmp_path / ".venv" / "Scripts" / "yt-dlp.exe"
    ffmpeg = tmp_path / "external tools" / "ffmpeg.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"test executable")
    ffmpeg.parent.mkdir(parents=True)
    ffmpeg.write_bytes(b"test executable")
    cache = MediaCache(tmp_path / ".runtime")
    return YtDlpDownloader(executable, ffmpeg, cache, runner), cache


def test_downloader_uses_resumable_e_drive_output_and_marks_completion(tmp_path: Path) -> None:
    runner = RecordingRunner()
    downloader, cache = make_downloader(tmp_path, runner)
    video = make_video()

    artifact = downloader.download(video)

    expected = cache.video_path(video.platform, video.video_id, "mp4")
    arguments, options = runner.calls[0]
    assert artifact.path == expected
    assert cache.is_complete(expected) is True
    assert arguments[0].endswith("yt-dlp.exe")
    assert arguments[arguments.index("--output") + 1] == str(expected)
    assert "--continue" in arguments
    assert "--part" in arguments
    assert "--no-playlist" in arguments
    assert "--no-config" in arguments
    assert arguments[arguments.index("--cache-dir") + 1] == str(
        tmp_path / ".runtime" / "cache" / "yt-dlp"
    )
    assert arguments[arguments.index("--ffmpeg-location") + 1] == str(
        (tmp_path / "external tools").resolve()
    )
    assert arguments[-1] == video.url
    assert options["sensitive_values"] == [video.url]


def test_downloader_reuses_verified_cache_without_starting_process(tmp_path: Path) -> None:
    runner = RecordingRunner()
    downloader, _ = make_downloader(tmp_path, runner)
    video = make_video()
    expected = downloader.download(video)
    runner.calls.clear()

    assert downloader.download(video) == expected
    assert runner.calls == []


def test_downloader_replaces_unverified_final_file(tmp_path: Path) -> None:
    runner = RecordingRunner()
    downloader, cache = make_downloader(tmp_path, runner)
    video = make_video()
    target = cache.video_path(video.platform, video.video_id, "mp4")
    target.parent.mkdir(parents=True)
    target.write_bytes(b"unverified media")

    artifact = downloader.download(video)

    assert runner.calls
    assert target.read_bytes() == b"downloaded media"
    assert artifact.size_bytes == len(b"downloaded media")


def test_downloader_keeps_part_file_unverified_when_cancelled(tmp_path: Path) -> None:
    runner = RecordingRunner("cancel")
    downloader, cache = make_downloader(tmp_path, runner)
    video = make_video()

    checks = 0

    def cancellation_requested() -> bool:
        nonlocal checks
        checks += 1
        return checks > 1

    with pytest.raises(ProcessCancelledError):
        downloader.download(video, cancel_requested=cancellation_requested)

    target = cache.video_path(video.platform, video.video_id, "mp4")
    assert target.with_name(f"{target.name}.part").read_bytes() == b"partial media"
    assert cache.is_complete(target) is False
    assert isinstance(runner.calls[0][1]["cancel_requested"], Callable)


def test_downloader_preserves_clear_process_failure(tmp_path: Path) -> None:
    runner = RecordingRunner("failure")
    downloader, _ = make_downloader(tmp_path, runner)

    with pytest.raises(ProcessExecutionError, match="download media.*exit code 9"):
        downloader.download(make_video())


def test_downloader_uses_and_removes_platform_cookie_file(tmp_path: Path) -> None:
    class CookieRunner(RecordingRunner):
        cookie_path: Path | None = None
        cookie_content = ""

        def run(self, arguments: Sequence[str], **options: object) -> ProcessResult:
            cookie_index = list(arguments).index("--cookies")
            self.cookie_path = Path(arguments[cookie_index + 1])
            self.cookie_content = self.cookie_path.read_text(encoding="utf-8")
            return super().run(arguments, **options)

    runner = CookieRunner()
    executable = tmp_path / ".venv" / "Scripts" / "yt-dlp.exe"
    ffmpeg = tmp_path / ".runtime" / "ffmpeg" / "ffmpeg.exe"
    executable.parent.mkdir(parents=True)
    ffmpeg.parent.mkdir(parents=True)
    executable.write_bytes(b"tool")
    ffmpeg.write_bytes(b"tool")
    downloader = YtDlpDownloader(
        executable,
        ffmpeg,
        MediaCache(tmp_path / ".runtime"),
        runner,
        cookie_provider=lambda _platform: (
            {
                "name": "sessionid",
                "value": "private-value",
                "domain": ".douyin.com",
            },
        ),
    )

    downloader.download(make_video())

    assert "private-value" in runner.cookie_content
    assert runner.cookie_path is not None
    assert not runner.cookie_path.exists()


def test_downloader_rejects_success_without_output_file(tmp_path: Path) -> None:
    runner = RecordingRunner("missing")
    downloader, _ = make_downloader(tmp_path, runner)

    with pytest.raises(MediaDownloadError, match="reported success.*missing"):
        downloader.download(make_video())


def test_downloader_uses_bounded_resumable_network_options(tmp_path: Path) -> None:
    runner = RecordingRunner()
    downloader, _ = make_downloader(tmp_path, runner)

    downloader.download(make_video())

    arguments, options = runner.calls[0]
    for option, value in (
        ("--socket-timeout", "15"),
        ("--retries", "3"),
        ("--fragment-retries", "3"),
    ):
        assert arguments[arguments.index(option) + 1] == value
    assert "--newline" in arguments
    assert "--progress" in arguments
    assert options["timeout_seconds"] == 7200.0
    assert options["inactivity_timeout_seconds"] == 120.0


def test_downloader_restarts_inactive_process_and_preserves_partial_file(
    tmp_path: Path,
) -> None:
    class RecoveringRunner(RecordingRunner):
        def run(self, arguments: Sequence[str], **options: object) -> ProcessResult:
            call_arguments = list(arguments)
            self.calls.append((call_arguments, options))
            output = Path(call_arguments[call_arguments.index("--output") + 1])
            part = output.with_name(f"{output.name}.part")
            if len(self.calls) < 3:
                part.parent.mkdir(parents=True, exist_ok=True)
                part.write_bytes(part.read_bytes() + b"partial" if part.exists() else b"partial")
                raise ProcessInactivityError(str(options["stage"]), 120.0)
            assert part.read_bytes() == b"partialpartial"
            output.write_bytes(b"downloaded media")
            return ProcessResult("", "", 0)

    runner = RecoveringRunner()
    downloader, _ = make_downloader(tmp_path, runner)

    artifact = downloader.download(make_video())

    assert artifact.size_bytes == len(b"downloaded media")
    assert len(runner.calls) == 3


def test_downloader_fails_safely_after_three_inactive_attempts(tmp_path: Path) -> None:
    class InactiveRunner(RecordingRunner):
        def run(self, arguments: Sequence[str], **options: object) -> ProcessResult:
            self.calls.append((list(arguments), options))
            raise ProcessInactivityError(str(options["stage"]), 120.0)

    runner = InactiveRunner()
    downloader, _ = make_downloader(tmp_path, runner)

    with pytest.raises(
        MediaDownloadError,
        match="^视频下载连续 3 次无数据，请检查网络、登录状态或 Cookie 后重试$",
    ):
        downloader.download(make_video())

    assert len(runner.calls) == 3


def test_same_video_downloads_only_once_when_called_concurrently(tmp_path: Path) -> None:
    first_entered = threading.Event()
    second_entered = threading.Event()
    release = threading.Event()

    class BlockingRunner(RecordingRunner):
        def run(self, arguments: Sequence[str], **options: object) -> ProcessResult:
            if first_entered.is_set():
                second_entered.set()
            first_entered.set()
            release.wait(timeout=2)
            return super().run(arguments, **options)

    runner = BlockingRunner()
    downloader, _ = make_downloader(tmp_path, runner)
    results: list[object] = []

    def invoke() -> None:
        try:
            results.append(downloader.download(make_video()))
        except Exception as error:  # noqa: BLE001
            results.append(error)

    first = threading.Thread(target=invoke)
    second = threading.Thread(target=invoke)
    first.start()
    assert first_entered.wait(timeout=1)
    second.start()
    try:
        assert not second_entered.wait(timeout=0.2)
    finally:
        release.set()
        first.join(timeout=2)
        second.join(timeout=2)

    assert len(runner.calls) == 1
    assert len(results) == 2
    assert not any(isinstance(result, Exception) for result in results)

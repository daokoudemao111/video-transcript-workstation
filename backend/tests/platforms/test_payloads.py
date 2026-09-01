import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from app.db.types import Platform
from app.platforms.base import MediaStream
from app.platforms.bilibili import BilibiliAdapter
from app.platforms.douyin import DouyinAdapter
from app.platforms.errors import (
    PlatformAccessDeniedError,
    PlatformLoginRequiredError,
    PlatformRateLimitedError,
    PlatformTimeoutError,
    PlatformVerificationRequiredError,
    ResolverFailure,
    VideoNotFoundError,
    platform_error_message,
)

FIXTURES = Path(__file__).parent / "fixtures"


class FakeResolver:
    def __init__(self, payload: Mapping[str, Any] | Exception) -> None:
        self.payload = payload

    def extract(self, _url: str, **_kwargs: Any) -> Mapping[str, Any]:
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FakeSubtitleFetcher:
    def __init__(self, content: str) -> None:
        self.content = content

    def fetch(self, _url: str) -> str:
        return self.content


def load_json(name: str) -> Mapping[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_bilibili_maps_metadata_subtitles_and_separate_media_streams() -> None:
    adapter = BilibiliAdapter(
        FakeResolver(load_json("bilibili_info.json")),
        FakeSubtitleFetcher((FIXTURES / "bilibili_subtitle.json").read_text(encoding="utf-8")),
    )
    video = adapter.resolve_video("https://www.bilibili.com/video/BV1xx411c7mD")

    assert video.platform is Platform.BILIBILI
    assert (video.video_id, video.title, video.author) == (
        "BV1xx411c7mD",
        "B站固定样本",
        "示例UP主",
    )
    assert video.duration_seconds == 12.5

    subtitles = adapter.fetch_subtitles(video)
    assert subtitles is not None
    assert subtitles.language == "zh-CN"
    assert subtitles.source_kind == "platform"
    assert [(item.start_seconds, item.end_seconds, item.text) for item in subtitles.segments] == [
        (0.5, 2.0, "第一句字幕"),
        (2.1, 4.8, "第二句字幕"),
    ]

    media = adapter.resolve_media(video)
    assert media.streams == (
        MediaStream("video-80", "https://media.example.test/bili-video.m4s", "mp4", True, False),
        MediaStream("audio-30280", "https://media.example.test/bili-audio.m4s", "m4a", False, True),
    )


def test_douyin_maps_ai_vtt_subtitles_and_combined_media() -> None:
    adapter = DouyinAdapter(
        FakeResolver(load_json("douyin_info.json")),
        FakeSubtitleFetcher((FIXTURES / "douyin_subtitle.vtt").read_text(encoding="utf-8")),
    )
    video = adapter.resolve_video("https://www.douyin.com/video/7380000000000000000")

    subtitles = adapter.fetch_subtitles(video)
    assert video.platform is Platform.DOUYIN
    assert video.title == "抖音固定样本"
    assert subtitles is not None
    assert subtitles.source_kind == "platform_ai"
    assert [segment.text for segment in subtitles.segments] == ["抖音第一句", "抖音第二句"]
    assert adapter.resolve_media(video).streams[0].has_audio is True
    assert adapter.resolve_media(video).streams[0].has_video is True


@pytest.mark.parametrize(
    ("code", "error_type"),
    [
        ("login_required", PlatformLoginRequiredError),
        ("access_denied", PlatformAccessDeniedError),
        ("verification_required", PlatformVerificationRequiredError),
        ("rate_limited", PlatformRateLimitedError),
        ("not_found", VideoNotFoundError),
    ],
)
def test_resolver_failures_become_actionable_platform_errors(
    code: str, error_type: type[Exception]
) -> None:
    adapter = BilibiliAdapter(FakeResolver(ResolverFailure(code, "sample diagnostic")))

    with pytest.raises(error_type, match="Bilibili"):
        adapter.resolve_video("https://www.bilibili.com/video/BV1xx411c7mD")


def test_timeout_failure_becomes_actionable_platform_error() -> None:
    adapter = BilibiliAdapter(FakeResolver(ResolverFailure("timeout", "private diagnostic")))

    with pytest.raises(PlatformTimeoutError) as captured:
        adapter.resolve_video("https://www.bilibili.com/video/BV1xx411c7mD")

    assert platform_error_message(captured.value) == (
        "获取视频信息超时，请检查网络、登录状态或 Cookie 后重试"
    )
    assert "private diagnostic" not in str(captured.value)

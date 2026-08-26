from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest
from app.db.types import Platform
from app.platforms.base import VideoDescriptor
from app.platforms.errors import UnsupportedPlatformError
from app.platforms.registry import PlatformAdapterRegistry


class FakeAdapter:
    def __init__(self, platform: Platform, host: str) -> None:
        self.platform = platform
        self.host = host

    def can_handle(self, url: str) -> bool:
        return self.host in url


def test_registry_selects_matching_adapter() -> None:
    bilibili = FakeAdapter(Platform.BILIBILI, "bilibili.com")
    douyin = FakeAdapter(Platform.DOUYIN, "douyin.com")
    registry = PlatformAdapterRegistry([bilibili, douyin])

    assert registry.for_url("https://www.bilibili.com/video/BV1xx") is bilibili
    assert registry.for_url("https://www.douyin.com/video/123") is douyin


def test_registry_rejects_unknown_platform() -> None:
    registry = PlatformAdapterRegistry([])

    with pytest.raises(UnsupportedPlatformError, match="example.com"):
        registry.for_url("https://example.com/video/1")


def test_video_descriptor_is_immutable_standard_data() -> None:
    video = VideoDescriptor(
        platform=Platform.BILIBILI,
        video_id="BV1xx411c7mD",
        url="https://www.bilibili.com/video/BV1xx411c7mD",
        title="示例视频",
        author="作者",
        cover_url=None,
        duration_seconds=12.5,
    )

    with pytest.raises(FrozenInstanceError):
        video.title = "changed"  # type: ignore[misc]


def test_platform_package_does_not_import_processing_pipeline() -> None:
    package = Path(__file__).resolve().parents[2] / "app" / "platforms"
    forbidden = ("app.tasks", "app.asr", "app.fusion", "app.refinement")

    for module in package.glob("*.py"):
        content = module.read_text(encoding="utf-8")
        assert not any(name in content for name in forbidden), module.name

from collections.abc import Iterable
from urllib.parse import urlsplit

from app.platforms.base import PlatformAdapter
from app.platforms.errors import UnsupportedPlatformError


class PlatformAdapterRegistry:
    def __init__(self, adapters: Iterable[PlatformAdapter]) -> None:
        self._adapters = tuple(adapters)

    def for_url(self, url: str) -> PlatformAdapter:
        for adapter in self._adapters:
            if adapter.can_handle(url):
                return adapter
        host = urlsplit(url).hostname or url
        raise UnsupportedPlatformError(f"Unsupported video platform: {host}")

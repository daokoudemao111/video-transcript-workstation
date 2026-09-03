"""Bounded recovery and short-lived metadata reuse across Douyin pipeline stages."""
from collections.abc import Callable, Mapping
from typing import Any

from app.media.process import ProcessCancelledError
from app.platforms.errors import ResolverFailure
from app.platforms.runtime import YtDlpMetadataResolver


def wait_for_recovery(seconds: float, cancel: Callable[[], bool] | None) -> None:
    import time

    deadline = time.monotonic() + seconds
    while True:
        if cancel and cancel():
            raise ProcessCancelledError('platform recovery cancelled')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.1, remaining))


class DouyinRecoveringResolver:
    def __init__(self, resolver: YtDlpMetadataResolver,
                 refresh_session: Callable[[], None] | None = None) -> None:
        self._resolver = resolver
        self._refresh_session = refresh_session

    def extract(self, url: str, *, cancel_requested: Callable[[], bool] | None = None
                ) -> Mapping[str, Any]:
        for attempt in range(3):
            if cancel_requested and cancel_requested():
                raise ProcessCancelledError('metadata cancelled')
            if attempt:
                wait_for_recovery((2, 5)[attempt - 1], cancel_requested)
                if attempt == 1 and self._refresh_session is not None:
                    self._refresh_session()
            try:
                return self._resolver.download_snapshot(
                    url, refresh=attempt > 0, cancel_requested=cancel_requested,
                ).payload
            except ResolverFailure as error:
                if attempt == 2 or error.code not in {
                    'access_denied', 'session_refresh', 'rate_limited', 'timeout',
                }:
                    raise
        raise AssertionError('unreachable')

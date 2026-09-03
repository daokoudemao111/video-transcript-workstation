from types import SimpleNamespace

import pytest
from app.platforms.errors import ResolverFailure
from app.platforms.runtime import _classify_resolver_error


@pytest.mark.parametrize('failures,expected', [(1, 2), (3, 3)])
def test_initial_metadata_has_bounded_session_recovery(monkeypatch, failures, expected):
    from app.platforms import douyin_recovery as module
    calls = []
    refreshes = []
    monkeypatch.setattr(module, 'wait_for_recovery', lambda *_: None)

    class Resolver:
        def download_snapshot(self, url, *, refresh, cancel_requested):
            calls.append(refresh)
            if len(calls) <= failures:
                raise ResolverFailure('access_denied', 'denied')
            return SimpleNamespace(payload={'id': '12345678'})

    resolver = module.DouyinRecoveringResolver(Resolver(), lambda: refreshes.append(True))
    if failures == 3:
        with pytest.raises(ResolverFailure, match='denied'):
            resolver.extract('https://www.douyin.com/video/12345678')
    else:
        assert resolver.extract('https://www.douyin.com/video/12345678')['id'] == '12345678'
    assert calls == [False] + [True] * (expected - 1)
    assert refreshes == [True]


def test_private_video_is_terminal():
    assert _classify_resolver_error('HTTP 403: private video').code == 'not_found'

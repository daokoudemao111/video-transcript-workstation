from types import SimpleNamespace

import pytest
from app.db.types import Platform
from app.platforms.session import PlaywrightBrowserSessionBackend


@pytest.mark.parametrize('state,expected', [('account', True), ('login', False),
                                          ('unknown', TimeoutError), ('challenge', PermissionError)])
def test_online_check_uses_fresh_page_not_saved_cookie(state, expected):
    visited = []

    def locator(visible):
        result = SimpleNamespace(count=lambda: int(visible), is_visible=lambda: visible)
        result.first = result
        return result

    page = SimpleNamespace(
        goto=lambda *args, **kwargs: visited.append((args, kwargs)),
        locator=lambda _: locator(state in ('account', 'challenge')),
        get_by_text=lambda text, **_: locator(
            (state == 'login' and text == '登录') or
            (state == 'challenge' and text == '请完成安全验证')),
        wait_for_timeout=lambda _: None,
    )
    backend = PlaywrightBrowserSessionBackend()
    backend._contexts[Platform.DOUYIN] = SimpleNamespace(
        pages=[page], cookies=lambda: [{'name': 'sessionid', 'value': 'old-cookie'}],
    )
    if isinstance(expected, type):
        with pytest.raises(expected):
            backend.verify_login(Platform.DOUYIN, 'https://www.douyin.com/')
    else:
        assert backend.verify_login(Platform.DOUYIN, 'https://www.douyin.com/') is expected
    assert visited[0][1]['timeout'] == 15000

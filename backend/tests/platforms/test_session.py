from __future__ import annotations

from pathlib import Path
from threading import Thread, get_ident
from typing import ClassVar

from app.db.types import Platform
from app.platforms.session import (
    PlatformSessionManager,
    PlaywrightBrowserSessionBackend,
    QRLoginResult,
    SessionStatus,
)


class FakeBrowserBackend:
    def __init__(self) -> None:
        self.opened: list[tuple[Platform, Path, str]] = []
        self.logged_in: set[Platform] = set()
        self.open_contexts: set[Platform] = set()
        self.closed = False
        self.activated: list[Platform] = []
        self.qr_results: dict[Platform, QRLoginResult] = {}
        self.closed_platforms: list[Platform] = []

    def open(self, platform: Platform, user_data_dir: Path, login_url: str) -> None:
        self.opened.append((platform, user_data_dir, login_url))
        self.open_contexts.add(platform)

    def is_open(self, platform: Platform) -> bool:
        return platform in self.open_contexts

    def activate(self, platform: Platform, login_url: str) -> None:
        self.activated.append(platform)

    def start_qr_login(
        self, platform: Platform, user_data_dir: Path, login_url: str
    ) -> QRLoginResult:
        self.open_contexts.add(platform)
        return self.qr_results.get(
            platform,
            QRLoginResult(SessionStatus.LOGGING_IN, "data:image/png;base64,cXI=", "请扫码"),
        )

    def open_background(
        self, platform: Platform, user_data_dir: Path, login_url: str
    ) -> None:
        self.open(platform, user_data_dir, login_url)

    def poll_qr_login(self, platform: Platform) -> QRLoginResult:
        return self.qr_results.get(
            platform,
            QRLoginResult(SessionStatus.LOGGING_IN, None, "等待扫码"),
        )

    def close_platform(self, platform: Platform) -> None:
        self.open_contexts.discard(platform)
        self.closed_platforms.append(platform)

    def open_page(self, platform: Platform, url: str) -> object:
        if platform not in self.open_contexts:
            raise PermissionError("not open")
        return {"platform": platform, "url": url}

    def is_logged_in(self, platform: Platform) -> bool:
        return platform in self.logged_in

    def cookies(self, platform: Platform) -> tuple[dict[str, str], ...]:
        return ({"name": "session", "value": "secret"},) if platform in self.logged_in else ()

    def close(self) -> None:
        self.closed = True


def test_login_uses_platform_specific_runtime_directory(tmp_path: Path) -> None:
    backend = FakeBrowserBackend()
    manager = PlatformSessionManager(tmp_path, backend=backend)

    manager.login(Platform.DOUYIN)

    assert backend.opened == [
        (Platform.DOUYIN, tmp_path / "browsers" / "douyin", "https://www.douyin.com/")
    ]
    assert manager.status(Platform.DOUYIN) is SessionStatus.LOGGING_IN


def test_status_refresh_and_cookie_export_never_exposes_cookie_in_status(
    tmp_path: Path,
) -> None:
    backend = FakeBrowserBackend()
    manager = PlatformSessionManager(tmp_path, backend=backend)
    backend.logged_in.add(Platform.BILIBILI)
    manager.login(Platform.BILIBILI)

    assert manager.check(Platform.BILIBILI) is SessionStatus.LOGGED_IN
    assert manager.status(Platform.BILIBILI) is SessionStatus.LOGGED_IN
    assert manager.cookies(Platform.BILIBILI) == (
        {"name": "session", "value": "secret"},
    )


def test_cookies_are_available_from_runtime_cache_after_browser_closes(tmp_path: Path) -> None:
    backend = FakeBrowserBackend()
    backend.logged_in.add(Platform.BILIBILI)
    manager = PlatformSessionManager(tmp_path, backend=backend)
    manager.login(Platform.BILIBILI)
    assert manager.cookies(Platform.BILIBILI)
    backend.open_contexts.remove(Platform.BILIBILI)
    backend.logged_in.clear()
    assert manager.cookies(Platform.BILIBILI) == ({"name": "session", "value": "secret"},)
    manager.close()

    restarted = PlatformSessionManager(tmp_path, backend=FakeBrowserBackend())
    assert restarted.cookies(Platform.BILIBILI) == ({"name": "session", "value": "secret"},)
    restarted.close()


def test_expired_session_removes_cached_cookies(tmp_path: Path) -> None:
    backend = FakeBrowserBackend()
    backend.logged_in.add(Platform.BILIBILI)
    manager = PlatformSessionManager(tmp_path, backend=backend)
    manager.login(Platform.BILIBILI)
    manager.cookies(Platform.BILIBILI)
    backend.logged_in.clear()

    assert manager.check(Platform.BILIBILI) is SessionStatus.LOGGED_OUT
    assert manager.cookies(Platform.BILIBILI) == ()
    manager.close()


def test_successful_check_persists_cookies_without_collection_read(tmp_path: Path) -> None:
    backend = FakeBrowserBackend()
    backend.logged_in.add(Platform.BILIBILI)
    manager = PlatformSessionManager(tmp_path, backend=backend)
    manager.login(Platform.BILIBILI)
    assert manager.check(Platform.BILIBILI) is SessionStatus.LOGGED_IN
    manager.close()

    restarted = PlatformSessionManager(tmp_path, backend=FakeBrowserBackend())
    assert restarted.cookies(Platform.BILIBILI) == ({"name": "session", "value": "secret"},)
    restarted.close()


def test_qr_login_starts_inside_workbench_and_success_closes_browser(tmp_path: Path) -> None:
    backend = FakeBrowserBackend()
    manager = PlatformSessionManager(tmp_path, backend=backend)

    started = manager.start_qr_login(Platform.BILIBILI)
    assert started.status is SessionStatus.LOGGING_IN
    assert started.qr_image == "data:image/png;base64,cXI="

    backend.logged_in.add(Platform.BILIBILI)
    backend.qr_results[Platform.BILIBILI] = QRLoginResult(
        SessionStatus.LOGGED_IN, None, "登录成功"
    )
    completed = manager.poll_qr_login(Platform.BILIBILI)

    assert completed.status is SessionStatus.LOGGED_IN
    assert manager.cookies(Platform.BILIBILI) == ({"name": "session", "value": "secret"},)
    assert backend.closed_platforms == [Platform.BILIBILI]
    manager.close()


def test_closing_qr_dialog_cancels_only_that_platform_login(tmp_path: Path) -> None:
    backend = FakeBrowserBackend()
    manager = PlatformSessionManager(tmp_path, backend=backend)
    manager.start_qr_login(Platform.DOUYIN)

    manager.cancel_qr_login(Platform.DOUYIN)

    assert manager.status(Platform.DOUYIN) is SessionStatus.LOGGED_OUT
    assert backend.closed_platforms == [Platform.DOUYIN]
    manager.close()


def test_logout_removes_only_selected_platform_session(tmp_path: Path) -> None:
    bilibili_profile = tmp_path / "browsers" / "bilibili"
    douyin_profile = tmp_path / "browsers" / "douyin"
    bilibili_profile.mkdir(parents=True)
    douyin_profile.mkdir(parents=True)
    (bilibili_profile / "cookies.json").write_text(
        '[{"name":"SESSDATA","value":"secret","domain":".bilibili.com"}]',
        encoding="utf-8",
    )
    (bilibili_profile / "profile-marker").write_text("bilibili", encoding="utf-8")
    (douyin_profile / "profile-marker").write_text("douyin", encoding="utf-8")
    backend = FakeBrowserBackend()
    manager = PlatformSessionManager(tmp_path, backend=backend)
    manager.login(Platform.BILIBILI)

    manager.logout(Platform.BILIBILI)

    assert backend.closed_platforms == [Platform.BILIBILI]
    assert manager.status(Platform.BILIBILI) is SessionStatus.LOGGED_OUT
    assert manager.cookies(Platform.BILIBILI) == ()
    assert not bilibili_profile.exists()
    assert (douyin_profile / "profile-marker").read_text(encoding="utf-8") == "douyin"
    manager.close()


def test_restarted_manager_checks_saved_cookie_online(tmp_path: Path) -> None:
    cookie_path = tmp_path / "browsers" / "bilibili" / "cookies.json"
    cookie_path.parent.mkdir(parents=True)
    cookie_path.write_text(
        '[{"name":"SESSDATA","value":"secret","domain":".bilibili.com"}]',
        encoding="utf-8",
    )
    backend = FakeBrowserBackend()
    manager = PlatformSessionManager(tmp_path, backend=backend)

    assert manager.status(Platform.BILIBILI).value == 'cached'
    assert manager.check(Platform.BILIBILI) is SessionStatus.LOGGED_OUT
    assert len(backend.opened) == 1
    assert not cookie_path.exists()
    manager.close()


def test_online_check_failure_preserves_saved_cookie(tmp_path: Path) -> None:
    class OfflineBackend(FakeBrowserBackend):
        def verify_login(self, platform, url):
            raise TimeoutError('network unavailable')
    cookie_path = tmp_path / 'browsers' / 'douyin' / 'cookies.json'
    cookie_path.parent.mkdir(parents=True)
    cookie_path.write_text('[{"name":"sessionid","value":"keep-me"}]')
    manager = PlatformSessionManager(tmp_path, backend=OfflineBackend())
    try:
        assert manager.check(Platform.DOUYIN).value == 'cached'
        assert 'keep-me' in cookie_path.read_text()
    finally:
        manager.close()


def test_online_check_exposes_safe_reason_without_exception_details(tmp_path: Path) -> None:
    class OfflineBackend(FakeBrowserBackend):
        def verify_login(self, platform, url):
            raise TimeoutError('private host and cookie details')
    cookie_path = tmp_path / 'browsers' / 'douyin' / 'cookies.json'
    cookie_path.parent.mkdir(parents=True)
    cookie_path.write_text('[{"name":"sessionid","value":"keep-me"}]')
    manager = PlatformSessionManager(tmp_path, backend=OfflineBackend())
    try:
        assert manager.check(Platform.DOUYIN) is SessionStatus.CACHED
        message = manager.check_message(Platform.DOUYIN)
        assert message == '抖音页面连接超时，无法在线确认；已保留登录信息'
        assert 'private' not in message
        assert 'cookie' not in message.lower()
    finally:
        manager.close()


def test_bilibili_online_check_does_not_show_douyin_label(tmp_path: Path) -> None:
    class OfflineBackend(FakeBrowserBackend):
        def verify_login(self, platform, url):
            raise TimeoutError('unavailable')
    cookie_path = tmp_path / 'browsers' / 'bilibili' / 'cookies.json'
    cookie_path.parent.mkdir(parents=True)
    cookie_path.write_text('[{"name":"SESSDATA","value":"keep-me"}]')
    manager = PlatformSessionManager(tmp_path, backend=OfflineBackend())
    try:
        assert manager.check(Platform.BILIBILI) is SessionStatus.CACHED
        assert manager.check_message(Platform.BILIBILI).startswith('B站页面连接超时')
    finally:
        manager.close()


def test_browser_start_failure_has_distinct_safe_message(tmp_path: Path) -> None:
    class BrokenBrowser(FakeBrowserBackend):
        def open_background(self, platform, user_data_dir, login_url):
            raise RuntimeError('C:/private/browser profile failed')
    cookie_path = tmp_path / 'browsers' / 'douyin' / 'cookies.json'
    cookie_path.parent.mkdir(parents=True)
    cookie_path.write_text('[{"name":"sessionid","value":"keep-me"}]')
    manager = PlatformSessionManager(tmp_path, backend=BrokenBrowser())
    try:
        assert manager.check(Platform.DOUYIN) is SessionStatus.CACHED
        assert manager.check_message(Platform.DOUYIN) == (
            '无法启动抖音登录检查浏览器；已保留登录信息'
        )
        assert 'private' not in manager.check_message(Platform.DOUYIN)
    finally:
        manager.close()


def test_collection_page_uses_background_session_then_closes_it(tmp_path: Path) -> None:
    cookie_path = tmp_path / "browsers" / "douyin" / "cookies.json"
    cookie_path.parent.mkdir(parents=True)
    cookie_path.write_text(
        '[{"name":"sessionid","value":"secret","domain":".douyin.com"}]',
        encoding="utf-8",
    )
    backend = FakeBrowserBackend()
    manager = PlatformSessionManager(tmp_path, backend=backend)

    result = manager.run_page(
        Platform.DOUYIN,
        "https://www.douyin.com/user/self",
        lambda page: page,
    )

    assert result == {
        "platform": Platform.DOUYIN,
        "url": "https://www.douyin.com/user/self",
    }
    assert backend.closed_platforms == [Platform.DOUYIN]
    manager.close()


def test_repeated_login_reuses_one_browser_backend(tmp_path: Path) -> None:
    backend = FakeBrowserBackend()
    manager = PlatformSessionManager(tmp_path, backend=backend)

    manager.login(Platform.BILIBILI)
    manager.login(Platform.BILIBILI)

    assert len(backend.opened) == 1
    assert backend.activated == [Platform.BILIBILI]
    manager.close()
    assert backend.closed is True


def test_login_reopens_browser_after_user_closes_window(tmp_path: Path) -> None:
    backend = FakeBrowserBackend()
    manager = PlatformSessionManager(tmp_path, backend=backend)

    manager.login(Platform.BILIBILI)
    backend.open_contexts.remove(Platform.BILIBILI)
    manager.login(Platform.BILIBILI)

    assert len(backend.opened) == 2


def test_browser_backend_calls_stay_on_one_thread(tmp_path: Path) -> None:
    backend = FakeBrowserBackend()
    backend.thread_ids = []
    original_open = backend.open
    original_is_open = backend.is_open

    def tracked_open(*args: object, **kwargs: object) -> None:
        backend.thread_ids.append(get_ident())
        original_open(*args, **kwargs)

    def tracked_is_open(*args: object, **kwargs: object) -> bool:
        backend.thread_ids.append(get_ident())
        return original_is_open(*args, **kwargs)

    backend.open = tracked_open  # type: ignore[method-assign]
    backend.is_open = tracked_is_open  # type: ignore[method-assign]
    manager = PlatformSessionManager(tmp_path, backend=backend)

    first = Thread(target=manager.login, args=(Platform.BILIBILI,))
    first.start()
    first.join()
    manager.login(Platform.BILIBILI)

    assert len(set(backend.thread_ids)) == 1
    manager.close()


def test_check_converts_closed_browser_errors_to_logged_out(tmp_path: Path) -> None:
    class BrokenBackend(FakeBrowserBackend):
        def is_logged_in(self, platform: Platform) -> bool:
            raise RuntimeError("browser closed")

    manager = PlatformSessionManager(tmp_path, backend=BrokenBackend())

    assert manager.check(Platform.BILIBILI) is SessionStatus.LOGGED_OUT


def test_playwright_backend_opens_visible_persistent_context(tmp_path: Path) -> None:
    calls: list[tuple[str, dict[str, object]]] = []

    class Page:
        def goto(self, url: str, *, wait_until: str) -> None:
            calls.append((url, {"wait_until": wait_until}))

    class Context:
        def __init__(self) -> None:
            self.pages = [Page()]

        def close(self) -> None:
            pass

    class Chromium:
        def launch_persistent_context(self, path: str, **options: object) -> Context:
            calls.append((path, options))
            return Context()

    class Playwright:
        chromium = Chromium()

        def stop(self) -> None:
            calls.append("stop")

    backend = PlaywrightBrowserSessionBackend(starter=lambda: Playwright())
    profile = tmp_path / "browsers" / "bilibili"

    backend.open(Platform.BILIBILI, profile, "https://www.bilibili.com/")

    assert calls[0] == (
        str(profile),
        {"headless": False, "accept_downloads": False, "channel": "msedge"},
    )
    assert calls[1] == (
        "https://www.bilibili.com/",
        {"wait_until": "domcontentloaded"},
    )


def test_playwright_backend_reports_disconnected_browser_as_closed() -> None:
    class Browser:
        def is_connected(self) -> bool:
            return False

    class Context:
        browser = Browser()

        def is_closed(self) -> bool:
            return False

    backend = PlaywrightBrowserSessionBackend()
    backend._contexts[Platform.BILIBILI] = Context()

    assert backend.is_open(Platform.BILIBILI) is False


def test_playwright_backend_accepts_douyin_session_cookie_as_logged_in() -> None:
    class Page:
        class Locator:
            def count(self) -> int:
                return 0

        def locator(self, marker: str) -> Locator:
            return self.Locator()

    class Context:
        pages: ClassVar[list[Page]] = [Page()]

        def cookies(self) -> list[dict[str, str]]:
            return [{"name": "sessionid", "value": "present", "domain": ".douyin.com"}]

    backend = PlaywrightBrowserSessionBackend()
    backend._contexts[Platform.DOUYIN] = Context()

    assert backend.is_logged_in(Platform.DOUYIN) is True


def test_playwright_backend_rejects_douyin_csrf_cookie_as_login_proof() -> None:
    class Page:
        class Locator:
            def count(self) -> int:
                return 0

        def locator(self, _marker: str) -> Locator:
            return self.Locator()

    class Context:
        pages: ClassVar[list[Page]] = [Page()]

        def cookies(self) -> list[dict[str, str]]:
            return [
                {
                    "name": "passport_csrf_token",
                    "value": "visitor-only",
                    "domain": ".douyin.com",
                }
            ]

    backend = PlaywrightBrowserSessionBackend()
    backend._contexts[Platform.DOUYIN] = Context()

    assert backend.is_logged_in(Platform.DOUYIN) is False


def test_playwright_backend_selects_large_visible_qr_instead_of_social_icon(
    tmp_path: Path,
) -> None:
    launch_options: dict[str, object] = {}
    class EmptyLocator:
        def count(self) -> int:
            return 0

    class LoginButton:
        first: LoginButton

        def __init__(self) -> None:
            self.first = self

        def count(self) -> int:
            return 1

        def click(self) -> None:
            pass

    class Image:
        def __init__(self, source: str, width: int, height: int) -> None:
            self.source = source
            self.width = width
            self.height = height

        def wait_for(self, *, state: str, timeout: int) -> None:
            assert state == "visible"
            assert timeout == 12_000

        def get_attribute(self, name: str) -> str:
            assert name == "src"
            return self.source

        def is_visible(self) -> bool:
            return True

        def evaluate(self, _expression: str) -> dict[str, int]:
            return {"width": self.width, "height": self.height}

    class Images:
        def __init__(self) -> None:
            self.items = [
                Image("data:image/png;base64,real-qr", 160, 160),
                Image("data:image/png;base64,qq-icon", 56, 56),
            ]

        @property
        def last(self) -> Image:
            return self.items[-1]

        def count(self) -> int:
            return len(self.items)

        def nth(self, index: int) -> Image:
            return self.items[index]

    class Page:
        def goto(self, _url: str, *, wait_until: str) -> None:
            assert wait_until == "domcontentloaded"

        def get_by_text(self, text: str, *, exact: bool) -> LoginButton:
            assert text == "登录"
            assert exact is True
            return LoginButton()

        def locator(self, selector: str) -> EmptyLocator | Images:
            if selector == "img[src^='data:image']":
                return Images()
            return EmptyLocator()

    class Context:
        pages: ClassVar[list[Page]] = [Page()]

        def cookies(self) -> list[dict[str, str]]:
            return []

        def close(self) -> None:
            pass

    class Chromium:
        def launch_persistent_context(self, _path: str, **options: object) -> Context:
            launch_options.update(options)
            return Context()

    class Playwright:
        chromium = Chromium()

        def stop(self) -> None:
            pass

    backend = PlaywrightBrowserSessionBackend(starter=lambda: Playwright())

    result = backend.start_qr_login(
        Platform.BILIBILI,
        tmp_path / "bilibili-profile",
        "https://www.bilibili.com/",
    )
    backend.close()

    assert result.qr_image == "data:image/png;base64,real-qr"
    assert launch_options["channel"] == "msedge"


def test_playwright_backend_replaces_closed_context_on_reopen(tmp_path: Path) -> None:
    calls: list[str] = []

    class Context:
        def __init__(self, closed: bool) -> None:
            self.closed = closed
            self.pages = []

        def is_closed(self) -> bool:
            return self.closed

        def close(self) -> None:
            calls.append("close")

        def new_page(self) -> object:
            return type("Page", (), {"goto": lambda self, url, wait_until: None})()

    class Chromium:
        def launch_persistent_context(self, path: str, **options: object) -> Context:
            calls.append(path)
            return Context(False)

    class Playwright:
        chromium = Chromium()

        def stop(self) -> None:
            calls.append("stop")

    backend = PlaywrightBrowserSessionBackend(starter=lambda: Playwright())
    old = Context(True)
    backend._contexts[Platform.BILIBILI] = old
    backend._playwright = Playwright()

    backend.open(Platform.BILIBILI, tmp_path / "profile", "https://www.bilibili.com/")

    assert calls == ["close", "stop", str(tmp_path / "profile")]

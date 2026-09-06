from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, ClassVar, Protocol
from urllib.parse import urlsplit

from app.db.types import Platform
from app.platforms.errors import ResolverFailure


class SessionStatus(StrEnum):
    CACHED = 'cached'
    LOGGED_OUT = "logged_out"
    LOGGING_IN = "logging_in"
    LOGGED_IN = "logged_in"
    EXPIRED = "expired"
    VERIFICATION_REQUIRED = "verification_required"


class SessionCheckUnavailable(TimeoutError):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True, slots=True)
class QRLoginResult:
    status: SessionStatus
    qr_image: str | None
    message: str


class BrowserSessionBackend(Protocol):
    def open(self, platform: Platform, user_data_dir: Path, login_url: str) -> None: ...

    def open_background(
        self, platform: Platform, user_data_dir: Path, login_url: str
    ) -> None: ...

    def is_open(self, platform: Platform) -> bool: ...

    def activate(self, platform: Platform, login_url: str) -> None: ...

    def start_qr_login(
        self, platform: Platform, user_data_dir: Path, login_url: str
    ) -> QRLoginResult: ...

    def poll_qr_login(self, platform: Platform) -> QRLoginResult: ...

    def close_platform(self, platform: Platform) -> None: ...

    def is_logged_in(self, platform: Platform) -> bool: ...

    def cookies(self, platform: Platform) -> tuple[dict[str, str], ...]: ...

    def close(self) -> None: ...

    def open_page(self, platform: Platform, url: str) -> Any: ...


class PlaywrightBrowserSessionBackend:
    """Owns persistent browser contexts for the two platform sessions."""

    _LOGIN_MARKERS: ClassVar[dict[Platform, tuple[str, ...]]] = {
        Platform.BILIBILI: (".header-avatar-wrap", ".bili-mini-content"),
        Platform.DOUYIN: ("[data-e2e='user-avatar']", "[data-e2e='user-profile']"),
    }
    _LOGIN_COOKIE_NAMES: ClassVar[dict[Platform, frozenset[str]]] = {
        Platform.BILIBILI: frozenset({"SESSDATA", "bili_jct", "DedeUserID"}),
        Platform.DOUYIN: frozenset({"sessionid", "sessionid_ss", "sid_guard"}),
    }

    def __init__(self, *, starter: Callable[[], Any] | None = None) -> None:
        self._starter = starter
        self._playwright: Any | None = None
        self._contexts: dict[Platform, object] = {}

    @staticmethod
    def _browser_options(*, background: bool) -> list[dict[str, Any]]:
        common: dict[str, Any] = {"headless": False, "accept_downloads": False}
        if background:
            common["args"] = ["--window-position=-32000,-32000", "--window-size=1000,800"]
        bundled = Path.cwd() / "browser" / "chrome.exe"
        options: list[dict[str, Any]] = []
        if bundled.is_file():
            options.append({**common, "executable_path": str(bundled)})
        options.append({**common, "channel": "msedge"})
        options.append(common)
        return options

    def _launch_context(self, user_data_dir: Path, *, background: bool) -> Any:
        last_error: Exception | None = None
        for options in self._browser_options(background=background):
            try:
                return self._playwright.chromium.launch_persistent_context(
                    str(user_data_dir), **options
                )
            except Exception as error:  # noqa: BLE001 - browser discovery fallback
                last_error = error
        raise RuntimeError("无法启动登录浏览器，请重新安装软件或安装 Microsoft Edge") from last_error

    def open(self, platform: Platform, user_data_dir: Path, login_url: str) -> None:
        self._open_context(platform, user_data_dir, login_url, background=False)

    def open_background(
        self, platform: Platform, user_data_dir: Path, login_url: str
    ) -> None:
        self._open_context(platform, user_data_dir, login_url, background=True)

    def _open_context(
        self,
        platform: Platform,
        user_data_dir: Path,
        login_url: str,
        *,
        background: bool,
    ) -> None:
        if platform in self._contexts:
            if self.is_open(platform):
                return
            stale = self._contexts.pop(platform)
            try:
                stale.close()
            except Exception:  # noqa: BLE001,S110 - stale browser teardown is best effort
                pass
            if not self._contexts and self._playwright is not None:
                self._playwright.stop()
                self._playwright = None
        if self._playwright is None:
            if self._starter is None:
                from playwright.sync_api import sync_playwright

                self._playwright = sync_playwright().start()
            else:
                self._playwright = self._starter()
        context = self._launch_context(user_data_dir, background=background)
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(login_url, wait_until="domcontentloaded")
        self._contexts[platform] = context

    def is_logged_in(self, platform: Platform) -> bool:
        context = self._contexts.get(platform)
        if context is None:
            return False
        page = context.pages[0] if context.pages else context.new_page()
        for marker in self._LOGIN_MARKERS[platform]:
            if page.locator(marker).count() > 0:
                return True
        return any(
            item.get("name") in self._LOGIN_COOKIE_NAMES[platform]
            and bool(item.get("value"))
            for item in context.cookies()
        )

    def verify_login(self, platform: Platform, url: str) -> bool:
        """Fresh page evidence, unlike the inexpensive cached-cookie heuristic."""
        context = self._contexts[platform]
        page = context.pages[0] if context.pages else context.new_page()
        response = page.goto(url, wait_until='domcontentloaded', timeout=15000)
        if response is not None and response.status >= 400:
            raise SessionCheckUnavailable('page_unavailable')
        for _ in range(20):
            for text in ('请完成安全验证', '拖动滑块'):
                challenge = page.get_by_text(text, exact=False)
                if challenge.count() and challenge.first.is_visible():
                    raise PermissionError('platform verification required')
            for marker in self._LOGIN_MARKERS[platform]:
                account = page.locator(marker)
                if account.count() and account.first.is_visible():
                    return True
            page.wait_for_timeout(250)
        for text in ('登录', '扫码登录'):
            login = page.get_by_text(text, exact=True)
            if login.count() and login.first.is_visible():
                return False
        current_url = urlsplit(str(getattr(page, 'url', '')))
        if (
            platform is Platform.DOUYIN
            and current_url.scheme == 'https'
            and current_url.hostname in {'douyin.com', 'www.douyin.com'}
            and current_url.path.startswith('/user/')
            and any(
                item.get('name') in self._LOGIN_COOKIE_NAMES[platform]
                and bool(item.get('value'))
                for item in context.cookies()
            )
        ):
            return True
        # A changed page or unavailable account marker is not proof of logout.
        raise SessionCheckUnavailable('marker_unknown')

    def activate(self, platform: Platform, login_url: str) -> None:
        context = self._contexts.get(platform)
        if context is None:
            raise PermissionError("platform browser is not open")
        page = context.pages[0] if context.pages else context.new_page()
        if not page.url or page.url == "about:blank":
            page.goto(login_url, wait_until="domcontentloaded")
        page.bring_to_front()

    def start_qr_login(
        self, platform: Platform, user_data_dir: Path, login_url: str
    ) -> QRLoginResult:
        self.close_platform(platform)
        if self._playwright is None:
            if self._starter is None:
                from playwright.sync_api import sync_playwright

                self._playwright = sync_playwright().start()
            else:
                self._playwright = self._starter()
        context = self._launch_context(user_data_dir, background=True)
        self._contexts[platform] = context
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(login_url, wait_until="domcontentloaded")
        if self.is_logged_in(platform):
            return QRLoginResult(SessionStatus.LOGGED_IN, None, "当前账号已经登录")
        login_button = page.get_by_text("登录", exact=True)
        if login_button.count() > 0:
            login_button.first.click()
        try:
            source = self._find_qr_image_source(page)
        except Exception as error:
            raise PermissionError("platform QR code is unavailable") from error
        return QRLoginResult(SessionStatus.LOGGING_IN, source, "请使用手机扫码并确认登录")

    @staticmethod
    def _find_qr_image_source(page: Any) -> str:
        images = page.locator("img[src^='data:image']")
        for attempt in range(48):
            for index in range(images.count()):
                image = images.nth(index)
                if not image.is_visible():
                    continue
                size = image.evaluate(
                    "element => ({ width: element.naturalWidth, height: element.naturalHeight })"
                )
                width = int(size.get("width", 0))
                height = int(size.get("height", 0))
                if min(width, height) < 120 or abs(width - height) > 20:
                    continue
                source = image.get_attribute("src")
                if source and source.startswith("data:image"):
                    return source
            if attempt < 47:
                page.wait_for_timeout(250)
        raise PermissionError("platform QR code is unavailable")

    def poll_qr_login(self, platform: Platform) -> QRLoginResult:
        if not self.is_open(platform):
            return QRLoginResult(SessionStatus.EXPIRED, None, "二维码登录已关闭")
        if self.is_logged_in(platform):
            return QRLoginResult(SessionStatus.LOGGED_IN, None, "登录成功")
        context = self._contexts[platform]
        page = context.pages[0] if context.pages else context.new_page()
        expired_text = page.get_by_text("二维码已失效", exact=False)
        if expired_text.count() > 0 and expired_text.first.is_visible():
            return QRLoginResult(SessionStatus.EXPIRED, None, "二维码已失效，请重新获取")
        return QRLoginResult(SessionStatus.LOGGING_IN, None, "等待扫码确认")

    def close_platform(self, platform: Platform) -> None:
        context = self._contexts.pop(platform, None)
        if context is not None:
            try:
                context.close()
            except Exception:  # noqa: BLE001,S110 - browser teardown is best effort
                pass
        if not self._contexts and self._playwright is not None:
            self._playwright.stop()
            self._playwright = None

    def is_open(self, platform: Platform) -> bool:
        context = self._contexts.get(platform)
        if context is None:
            return False
        try:
            is_closed = getattr(context, "is_closed", None)
            if callable(is_closed) and is_closed():
                return False
            browser = getattr(context, "browser", None)
            is_connected = getattr(browser, "is_connected", None)
            if callable(is_connected) and not is_connected():
                return False
            return bool(context.pages)
        except Exception:  # noqa: BLE001 - a closed external browser has varied errors
            return False

    def open_page(self, platform: Platform, url: str) -> Any:
        context = self._contexts.get(platform)
        if context is None:
            raise PermissionError("platform login is required before opening a collection")
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(url, wait_until="domcontentloaded")
        return page

    def cookies(self, platform: Platform) -> tuple[dict[str, str], ...]:
        context = self._contexts.get(platform)
        if context is None:
            return ()
        return tuple(
            {"name": item["name"], "value": item["value"], "domain": item["domain"]}
            for item in context.cookies()
        )

    def close(self) -> None:
        for platform in tuple(self._contexts):
            self.close_platform(platform)


class PlatformSessionManager:
    LOGIN_URLS: ClassVar[dict[Platform, str]] = {
        Platform.BILIBILI: "https://www.bilibili.com/",
        Platform.DOUYIN: "https://www.douyin.com/",
    }
    CHECK_URLS: ClassVar[dict[Platform, str]] = {
        Platform.BILIBILI: "https://www.bilibili.com/",
        Platform.DOUYIN: "https://www.douyin.com/user/self",
    }
    LOGIN_COOKIE_NAMES: ClassVar[dict[Platform, frozenset[str]]] = {
        Platform.BILIBILI: frozenset({"SESSDATA", "bili_jct", "DedeUserID"}),
        Platform.DOUYIN: frozenset({"sessionid", "sessionid_ss", "sid_guard"}),
    }

    def __init__(self, runtime_root: Path, *, backend: BrowserSessionBackend) -> None:
        self._runtime_root = runtime_root.resolve()
        self._backend = backend
        self._statuses = {platform: SessionStatus.LOGGED_OUT for platform in Platform}
        self._check_messages = {platform: "尚未在线检查" for platform in Platform}
        self._opened: set[Platform] = set()
        self._cookie_cache: dict[Platform, tuple[dict[str, str], ...]] = {}
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="platform-browser")

    def _run(self, action: Callable[[], Any]) -> Any:
        return self._executor.submit(action).result()

    def login(self, platform: Platform) -> None:
        def action() -> None:
            if platform in self._opened and self._backend.is_open(platform):
                self._backend.activate(platform, self.LOGIN_URLS[platform])
                self._statuses[platform] = SessionStatus.LOGGING_IN
                return
            self._opened.discard(platform)
            user_data_dir = self._runtime_root / "browsers" / platform.value
            user_data_dir.mkdir(parents=True, exist_ok=True)
            self._backend.open(platform, user_data_dir, self.LOGIN_URLS[platform])
            self._opened.add(platform)
            self._statuses[platform] = SessionStatus.LOGGING_IN

        self._run(action)

    def start_qr_login(self, platform: Platform) -> QRLoginResult:
        def action() -> QRLoginResult:
            user_data_dir = self._runtime_root / "browsers" / platform.value
            user_data_dir.mkdir(parents=True, exist_ok=True)
            result = self._backend.start_qr_login(
                platform, user_data_dir, self.LOGIN_URLS[platform]
            )
            self._opened.add(platform)
            self._statuses[platform] = result.status
            if result.status is SessionStatus.LOGGED_IN:
                self._complete_qr_login(platform)
            return result

        return self._run(action)

    def poll_qr_login(self, platform: Platform) -> QRLoginResult:
        def action() -> QRLoginResult:
            result = self._backend.poll_qr_login(platform)
            self._statuses[platform] = result.status
            if result.status is SessionStatus.LOGGED_IN:
                self._complete_qr_login(platform)
            return result

        return self._run(action)

    def cancel_qr_login(self, platform: Platform) -> None:
        def action() -> None:
            self._backend.close_platform(platform)
            self._opened.discard(platform)
            if self._statuses[platform] is not SessionStatus.LOGGED_IN:
                self._statuses[platform] = SessionStatus.LOGGED_OUT

        self._run(action)

    def logout(self, platform: Platform) -> None:
        def action() -> None:
            self._backend.close_platform(platform)
            self._opened.discard(platform)
            self._cookie_cache.pop(platform, None)
            profile_root = (self._runtime_root / "browsers").resolve()
            platform_profile = (profile_root / platform.value).resolve()
            if platform_profile.parent != profile_root:
                raise RuntimeError("platform session path escaped browser storage")
            if platform_profile.exists():
                shutil.rmtree(platform_profile)
            self._statuses[platform] = SessionStatus.LOGGED_OUT

        self._run(action)

    def _complete_qr_login(self, platform: Platform) -> None:
        normalized = self._normalize_cookies(self._backend.cookies(platform))
        if normalized:
            self._cookie_cache[platform] = normalized
            self._save_cookie_cache(platform, normalized)
        self._backend.close_platform(platform)
        self._opened.discard(platform)
        self._statuses[platform] = SessionStatus.LOGGED_IN

    def check(self, platform: Platform) -> SessionStatus:
        def action() -> SessionStatus:
            opened_here = False
            cached = self._load_cookie_cache(platform)
            try:
                if platform not in self._opened or not self._backend.is_open(platform):
                    if not cached:
                        self._statuses[platform] = SessionStatus.LOGGED_OUT
                        self._check_messages[platform] = '本机没有已保存的登录信息，请先扫码登录'
                        return SessionStatus.LOGGED_OUT
                    self._backend.open_background(
                        platform,
                        self._runtime_root / 'browsers' / platform.value,
                        self.CHECK_URLS[platform],
                    )
                    self._opened.add(platform)
                    opened_here = True
                verify = getattr(self._backend, 'verify_login', None)
                logged_in = (
                    verify(platform, self.CHECK_URLS[platform])
                    if callable(verify)
                    else self._backend.is_logged_in(platform)
                )
            except PermissionError:
                self._statuses[platform] = SessionStatus.VERIFICATION_REQUIRED
                self._check_messages[platform] = '平台要求人工安全验证，请在登录页面完成验证'
            except Exception as error:  # noqa: BLE001 - inability to verify must not erase credentials
                self._statuses[platform] = SessionStatus.CACHED if cached else SessionStatus.LOGGED_OUT
                if isinstance(error, SessionCheckUnavailable):
                    reason = error.reason
                elif isinstance(error, RuntimeError):
                    reason = 'browser_unavailable'
                else:
                    reason = 'timeout'
                label = 'B站' if platform is Platform.BILIBILI else '抖音'
                self._check_messages[platform] = {
                    'page_unavailable': f'{label}页面返回异常，无法在线确认；已保留登录信息',
                    'marker_unknown': f'{label}页面结构已变化，无法确认账号状态；已保留登录信息',
                    'timeout': f'{label}页面连接超时，无法在线确认；已保留登录信息',
                    'browser_unavailable': f'无法启动{label}登录检查浏览器；已保留登录信息',
                }[reason]
            else:
                if logged_in:
                    self._statuses[platform] = SessionStatus.LOGGED_IN
                    self._check_messages[platform] = '已通过平台页面在线确认登录'
                    active_cookies = self._backend.cookies(platform)
                    normalized = self._normalize_cookies(active_cookies)
                    if normalized:
                        self._cookie_cache[platform] = normalized
                        self._save_cookie_cache(platform, normalized)
                else:
                    self._statuses[platform] = SessionStatus.LOGGED_OUT
                    self._check_messages[platform] = '平台页面明确显示未登录，请重新扫码'
                    self._cookie_cache.pop(platform, None)
                    try:
                        self._cookie_cache_path(platform).unlink()
                    except FileNotFoundError:
                        pass
            finally:
                if opened_here:
                    self._backend.close_platform(platform)
                    self._opened.discard(platform)
            return self._statuses[platform]

        return self._run(action)

    def check_message(self, platform: Platform) -> str:
        return self._run(lambda: self._check_messages[platform])

    def refresh_douyin_session(self) -> None:
        status = self.check(Platform.DOUYIN)
        if status is SessionStatus.VERIFICATION_REQUIRED:
            raise ResolverFailure('verification_required', 'manual verification required')
        if status in (SessionStatus.LOGGED_OUT, SessionStatus.EXPIRED):
            raise ResolverFailure('login_required', 'login required')
        # CACHED means inconclusive, not logged out. Let one fresh media request
        # decide; check() preserves the last credential set in that case.

    def status(self, platform: Platform) -> SessionStatus:
        def action() -> SessionStatus:
            if self._statuses[platform] is SessionStatus.LOGGED_OUT:
                cached = self._load_cookie_cache(platform)
                if self._has_login_cookie(platform, cached):
                    self._cookie_cache[platform] = cached
                    self._statuses[platform] = SessionStatus.CACHED
            return self._statuses[platform]

        return self._run(action)

    def _has_login_cookie(
        self, platform: Platform, cookies: tuple[dict[str, str], ...]
    ) -> bool:
        expected = self.LOGIN_COOKIE_NAMES[platform]
        return any(item.get("name") in expected and item.get("value") for item in cookies)

    def cookies(self, platform: Platform) -> tuple[dict[str, str], ...]:
        try:
            cookies = self._run(lambda: self._backend.cookies(platform))
        except Exception:  # noqa: BLE001 - fall back to encrypted cached cookies
            cookies = ()
        if cookies:
            normalized = self._normalize_cookies(cookies)
            if normalized:
                self._cookie_cache[platform] = normalized
                self._save_cookie_cache(platform, normalized)
                return normalized
        cached = self._cookie_cache.get(platform)
        if cached:
            return cached
        loaded = self._load_cookie_cache(platform)
        if loaded:
            self._cookie_cache[platform] = loaded
        return loaded

    @staticmethod
    def _normalize_cookies(cookies: Any) -> tuple[dict[str, str], ...]:
        return tuple(
            {str(key): str(value) for key, value in item.items()}
            for item in cookies
            if isinstance(item, dict) and item.get("name") and item.get("value")
        )

    def _cookie_cache_path(self, platform: Platform) -> Path:
        return self._runtime_root / "browsers" / platform.value / "cookies.json"

    def _save_cookie_cache(
        self, platform: Platform, cookies: tuple[dict[str, str], ...]
    ) -> None:
        path = self._cookie_cache_path(platform)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(list(cookies), ensure_ascii=True), encoding="utf-8")

    def _load_cookie_cache(self, platform: Platform) -> tuple[dict[str, str], ...]:
        try:
            raw = json.loads(self._cookie_cache_path(platform).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return ()
        if not isinstance(raw, list):
            return ()
        return tuple(
            {str(key): str(value) for key, value in item.items()}
            for item in raw
            if isinstance(item, dict) and item.get("name") and item.get("value")
        )

    def open_page(self, platform: Platform, url: str) -> Any:
        def action() -> Any:
            if platform not in self._opened or not self._backend.is_open(platform):
                if not self._load_cookie_cache(platform):
                    raise PermissionError("platform login is required before opening a collection")
                user_data_dir = self._runtime_root / "browsers" / platform.value
                user_data_dir.mkdir(parents=True, exist_ok=True)
                self._backend.open(platform, user_data_dir, self.LOGIN_URLS[platform])
                self._opened.add(platform)
            return self._backend.open_page(platform, url)

        return self._run(action)

    def run_page(self, platform: Platform, url: str, action: Callable[[Any], Any]) -> Any:
        def operation() -> Any:
            opened_here = False
            if platform not in self._opened or not self._backend.is_open(platform):
                if not self._load_cookie_cache(platform):
                    raise PermissionError("platform login is required before opening a collection")
                user_data_dir = self._runtime_root / "browsers" / platform.value
                user_data_dir.mkdir(parents=True, exist_ok=True)
                self._backend.open_background(platform, user_data_dir, self.LOGIN_URLS[platform])
                self._opened.add(platform)
                opened_here = True
            try:
                return action(self._backend.open_page(platform, url))
            finally:
                if opened_here:
                    self._backend.close_platform(platform)
                    self._opened.discard(platform)

        return self._run(operation)

    def close(self) -> None:
        self._run(self._backend.close)
        self._executor.shutdown(wait=True)

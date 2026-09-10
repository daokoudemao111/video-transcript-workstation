from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from app.db.base import Base
from app.db.session import create_sqlite_engine
from app.db.types import Platform
from app.main import create_app
from app.platforms.collections import CollectionSummary, CollectionVideo
from app.platforms.session import QRLoginResult, SessionStatus


class FakeSessionManager:
    def __init__(self) -> None:
        self.states = {
            Platform.BILIBILI: SessionStatus.LOGGED_OUT,
            Platform.DOUYIN: SessionStatus.LOGGED_IN,
        }
        self.login_calls: list[Platform] = []
        self.check_calls: list[Platform] = []
        self.cancel_qr_calls: list[Platform] = []
        self.logout_calls: list[Platform] = []

    def status(self, platform: Platform) -> SessionStatus:
        return self.states[platform]

    def login(self, platform: Platform) -> None:
        self.login_calls.append(platform)
        self.states[platform] = SessionStatus.LOGGING_IN

    def check(self, platform: Platform) -> SessionStatus:
        self.check_calls.append(platform)
        return self.states[platform]

    def check_message(self, platform: Platform) -> str:
        return f"{platform.value} 安全检查原因"

    def start_qr_login(self, platform: Platform) -> QRLoginResult:
        self.states[platform] = SessionStatus.LOGGING_IN
        return QRLoginResult(
            SessionStatus.LOGGING_IN,
            "data:image/png;base64,cXI=",
            "请扫码",
        )

    def poll_qr_login(self, platform: Platform) -> QRLoginResult:
        return QRLoginResult(self.states[platform], None, "等待扫码")

    def cancel_qr_login(self, platform: Platform) -> None:
        self.cancel_qr_calls.append(platform)
        self.states[platform] = SessionStatus.LOGGED_OUT

    def logout(self, platform: Platform) -> None:
        self.logout_calls.append(platform)
        self.states[platform] = SessionStatus.LOGGED_OUT

    def cookies(self, _platform: Platform) -> tuple[dict[str, str], ...]:
        return ()

    def close(self) -> None:
        pass


class FakeCollectionService:
    def list_collections(self, platform: Platform) -> tuple[CollectionSummary, ...]:
        return (CollectionSummary(platform, "12", "我的收藏", 1),)

    def list_videos(
        self, platform: Platform, collection_id: str, *, page: int, page_size: int
    ) -> tuple[CollectionVideo, ...]:
        assert (collection_id, page, page_size) == ("12", 2, 10)
        return (
            CollectionVideo(
                platform,
                "BV1xx411c7mD",
                "收藏视频",
                "https://www.bilibili.com/video/BV1xx411c7mD",
                "https://i.example/cover.jpg",
                12.0,
                "作者",
            ),
        )

    def import_videos(
        self, platform: Platform, videos: list[CollectionVideo]
    ) -> object:
        return type("Result", (), {"created": tuple(videos), "existing": ()})()


def make_app(tmp_path: Path) -> tuple[object, FakeSessionManager]:
    settings_engine = create_sqlite_engine(tmp_path / ".runtime" / "database" / "app.db")
    Base.metadata.create_all(settings_engine)
    session_manager = FakeSessionManager()
    return (
        create_app(
            project_root=tmp_path,
            session_manager=session_manager,
            collection_service=FakeCollectionService(),
        ),
        session_manager,
    )


def request(
    app: object,
    method: str,
    path: str,
    payload: dict[str, object] | None = None,
) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)  # type: ignore[arg-type]
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, json=payload)

    return asyncio.run(send())


def test_lists_session_status_without_cookie_values(tmp_path: Path) -> None:
    app, _manager = make_app(tmp_path)

    response = request(app, "GET", "/api/platform-sessions")

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {"platform": "bilibili", "status": "logged_out"},
            {"platform": "douyin", "status": "logged_in"},
        ]
    }
    assert "cookie" not in response.text.lower()


def test_login_and_check_delegate_to_platform_session_manager(tmp_path: Path) -> None:
    settings_engine = create_sqlite_engine(tmp_path / ".runtime" / "database" / "app.db")
    Base.metadata.create_all(settings_engine)
    manager = FakeSessionManager()
    app = create_app(project_root=tmp_path, session_manager=manager)

    login = request(app, "POST", "/api/platform-sessions/bilibili/login")
    check = request(app, "POST", "/api/platform-sessions/bilibili/check")

    assert login.status_code == 202
    assert login.json() == {"platform": "bilibili", "status": "logging_in"}
    assert check.status_code == 200
    assert check.json() == {
        "platform": "bilibili",
        "status": "logging_in",
        "message": "bilibili 安全检查原因",
    }
    assert manager.login_calls == [Platform.BILIBILI]
    assert manager.check_calls == [Platform.BILIBILI]


def test_qr_login_api_starts_polls_and_closes_dialog(tmp_path: Path) -> None:
    app, manager = make_app(tmp_path)

    started = request(app, "POST", "/api/platform-sessions/bilibili/qr-login")
    polled = request(app, "GET", "/api/platform-sessions/bilibili/qr-login")
    closed = request(app, "DELETE", "/api/platform-sessions/bilibili/qr-login")

    assert started.status_code == 201
    assert started.json() == {
        "platform": "bilibili",
        "status": "logging_in",
        "qr_image": "data:image/png;base64,cXI=",
        "message": "请扫码",
    }
    assert polled.json()["status"] == "logging_in"
    assert closed.status_code == 204
    assert manager.cancel_qr_calls == [Platform.BILIBILI]


def test_logout_api_clears_selected_platform_session(tmp_path: Path) -> None:
    app, manager = make_app(tmp_path)

    response = request(app, "DELETE", "/api/platform-sessions/douyin")

    assert response.status_code == 204
    assert manager.logout_calls == [Platform.DOUYIN]
    assert manager.states[Platform.DOUYIN] is SessionStatus.LOGGED_OUT


def test_rejects_unknown_platform_session(tmp_path: Path) -> None:
    app, _manager = make_app(tmp_path)

    response = request(app, "POST", "/api/platform-sessions/unknown/login")

    assert response.status_code == 404


def test_lists_collection_videos_and_imports_selected_items(tmp_path: Path) -> None:
    app, _manager = make_app(tmp_path)

    collections = request(app, "GET", "/api/platforms/bilibili/collections")
    videos = request(app, "GET", "/api/platforms/bilibili/collections/12/videos?page=2&page_size=10")
    imported = request(
        app,
        "POST",
        "/api/collections/import",
        {
            "platform": "bilibili",
            "videos": [
                {
                    "video_id": "BV1xx411c7mD",
                    "title": "收藏视频",
                    "url": "https://www.bilibili.com/video/BV1xx411c7mD",
                    "cover_url": "https://i.example/cover.jpg",
                    "duration_seconds": 12,
                    "author": "作者",
                }
            ],
        },
    )

    assert collections.json()["items"][0]["name"] == "我的收藏"
    assert videos.json()["items"][0]["cover_url"] == "https://i.example/cover.jpg"
    assert imported.status_code == 200
    assert imported.json() == {"created": ["BV1xx411c7mD"], "existing": []}


def test_default_bilibili_collection_provider_uses_platform_cookie_scope(
    tmp_path: Path,
) -> None:
    settings_engine = create_sqlite_engine(tmp_path / ".runtime" / "database" / "app.db")
    Base.metadata.create_all(settings_engine)
    manager = FakeSessionManager()
    app = create_app(project_root=tmp_path, session_manager=manager)
    provider = app.state.collection_service._providers[Platform.BILIBILI]
    responses = iter(
        (
            {"data": {"mid": 123}},
            {"data": {"list": [{"id": 12, "title": "收藏", "media_count": 0}]}},
        )
    )
    provider._request = lambda *args, **kwargs: next(responses)  # type: ignore[method-assign]

    result = app.state.collection_service.list_collections(Platform.BILIBILI)

    assert result[0].collection_id == "12"
    assert manager.cookies(Platform.BILIBILI) == ()

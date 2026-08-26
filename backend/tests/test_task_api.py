from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from app.core.config import Settings
from app.db.base import Base
from app.db.models import Video
from app.db.session import create_sqlite_engine
from app.db.types import Platform, TaskStatus
from app.main import create_app
from app.platforms.errors import PlatformResponseError, UnsafeRedirectError
from app.tasks.repository import TaskRepository
from app.tasks.state_machine import TaskCommand
from sqlalchemy.orm import Session, sessionmaker


class RecordingExecutor:
    def __init__(self) -> None:
        self.events: list[str] = []

    def submit(self, task_id: int) -> None:
        self.events.append(f"submit:{task_id}")

    def resume(self, task_id: int) -> None:
        self.events.append(f"resume:{task_id}")

    def pause(self, task_id: int) -> None:
        self.events.append(f"pause:{task_id}")

    def cancel(self, task_id: int) -> None:
        self.events.append(f"cancel:{task_id}")

    def retry(self, task_id: int) -> None:
        self.events.append(f"retry:{task_id}")

    def shutdown(self, wait: bool = True) -> None:
        self.events.append(f"shutdown:{wait}")


def prepare_app(
    tmp_path: Path,
) -> tuple[object, TaskRepository, int, RecordingExecutor]:
    settings = Settings(project_root=tmp_path)
    engine = create_sqlite_engine(settings.database_path)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False, class_=Session)
    repository = TaskRepository(factory)
    with factory.begin() as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id="BV1abCDefGhI",
            title="离线测试视频",
            author="测试作者",
            url="https://www.bilibili.com/video/BV1abCDefGhI",
            cover_url="https://i.test/cover.jpg",
        )
        session.add(video)
        session.flush()
        video_id = video.id
    task_id = repository.create(video_id).id
    executor = RecordingExecutor()
    return (
        create_app(project_root=tmp_path, task_executor=executor),
        repository,
        task_id,
        executor,
    )


def request(
    app: object,
    method: str,
    path: str,
    payload: dict[str, object] | None = None,
) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(  # type: ignore[arg-type]
            app=app,
            raise_app_exceptions=False,
        )
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, json=payload)

    return asyncio.run(send())


def test_import_resolves_douyin_short_link_before_creating_task(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path)
    Base.metadata.create_all(create_sqlite_engine(settings.database_path))
    observed: list[str] = []

    def resolve(url: str) -> str:
        observed.append(url)
        return "https://www.douyin.com/video/7673309251879701766"

    app = create_app(project_root=tmp_path, short_link_resolver=resolve)
    response = request(
        app,
        "POST",
        "/api/videos/import",
        {"urls": ["https://v.douyin.com/yLMPLmSz1CI/"]},
    )

    assert response.status_code == 200
    assert observed == ["https://v.douyin.com/yLMPLmSz1CI"]
    assert response.json()["items"] == [
        {
            "platform": "douyin",
            "video_id": "7673309251879701766",
            "url": "https://www.douyin.com/video/7673309251879701766",
            "title": "7673309251879701766",
            "author": None,
            "cover_url": None,
            "duration_seconds": None,
        }
    ]
    listed = request(app, "GET", "/api/tasks")
    assert [item["video_id"] for item in listed.json()["items"]] == [
        "7673309251879701766"
    ]


def test_import_reports_short_link_failure_as_readable_400(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path)
    Base.metadata.create_all(create_sqlite_engine(settings.database_path))

    def fail(_url: str) -> str:
        raise PlatformResponseError("抖音短链接跳转失败，请检查网络后重试")

    app = create_app(project_root=tmp_path, short_link_resolver=fail)
    response = request(
        app,
        "POST",
        "/api/videos/import",
        {"urls": ["https://v.douyin.com/yLMPLmSz1CI/"]},
    )

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == "抖音短链接跳转失败，请检查网络后重试"


def test_import_maps_unsafe_redirect_to_chinese_400(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path)
    Base.metadata.create_all(create_sqlite_engine(settings.database_path))

    def fail(_url: str) -> str:
        raise UnsafeRedirectError("Redirect target resolved to a private address")

    app = create_app(project_root=tmp_path, short_link_resolver=fail)
    response = request(
        app,
        "POST",
        "/api/videos/import",
        {"urls": ["https://v.douyin.com/yLMPLmSz1CI/"]},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "短链接跳转地址不安全，已阻止访问"


def test_import_maps_invalid_short_link_destination_to_chinese_400(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path)
    Base.metadata.create_all(create_sqlite_engine(settings.database_path))
    app = create_app(
        project_root=tmp_path,
        short_link_resolver=lambda _url: "https://www.douyin.com/not-a-video",
    )

    response = request(
        app,
        "POST",
        "/api/videos/import",
        {"urls": ["https://v.douyin.com/yLMPLmSz1CI/"]},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "视频链接格式无效，请检查后重试"


def test_import_resolves_bilibili_short_link_without_metadata_parser(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path)
    Base.metadata.create_all(create_sqlite_engine(settings.database_path))
    app = create_app(
        project_root=tmp_path,
        short_link_resolver=lambda _url: (
            "https://www.bilibili.com/video/BV1xx411c7mD"
        ),
    )

    response = request(
        app,
        "POST",
        "/api/videos/import",
        {"urls": ["https://b23.tv/example"]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["video_id"] == "BV1xx411c7mD"
    listed = request(app, "GET", "/api/tasks")
    assert [item["video_id"] for item in listed.json()["items"]] == ["BV1xx411c7mD"]


def test_import_reports_unsupported_link_in_chinese(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path)
    Base.metadata.create_all(create_sqlite_engine(settings.database_path))
    app = create_app(project_root=tmp_path)

    response = request(
        app,
        "POST",
        "/api/videos/import",
        {"urls": ["https://example.com/not-a-video"]},
    )

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == "暂不支持此视频链接"


def test_task_list_includes_video_status_progress_and_error(tmp_path: Path) -> None:
    app, repository, task_id, _executor = prepare_app(tmp_path)
    repository.command(task_id, TaskCommand.START)
    repository.update_progress(task_id, stage="download", progress=0.25)
    repository.command(task_id, TaskCommand.FAIL, error_message="离线测试失败")

    response = request(app, "GET", "/api/tasks")

    assert response.status_code == 200
    assert response.json()["items"] == [
        {
            "id": task_id,
            "video_id": "BV1abCDefGhI",
            "platform": "bilibili",
            "title": "离线测试视频",
            "author": "测试作者",
            "cover_url": "https://i.test/cover.jpg",
            "status": "failed",
            "progress": 0.25,
            "current_stage": "download",
            "error_message": "离线测试失败",
            "retry_count": 0,
        }
    ]
    assert response.json()["page"] == 1
    assert response.json()["page_size"] == 10
    assert response.json()["total"] == 1
    assert response.json()["total_pages"] == 1


def test_task_list_uses_server_pagination_status_and_search(tmp_path: Path) -> None:
    app, repository, _task_id, _executor = prepare_app(tmp_path)
    settings = Settings(project_root=tmp_path)
    factory = sessionmaker(
        create_sqlite_engine(settings.database_path),
        expire_on_commit=False,
        class_=Session,
    )
    for index in range(11):
        with factory.begin() as session:
            video = Video(
                platform=Platform.DOUYIN,
                platform_video_id=f"douyin-{index}",
                title=f"旅行视频 {index}",
                author="分页作者" if index == 10 else "其他作者",
                url=f"https://www.douyin.com/video/{index}",
            )
            session.add(video)
            session.flush()
            video_id = video.id
        task = repository.create(video_id)
        if index == 10:
            with factory.begin() as session:
                row = session.get(type(task), task.id)
                assert row is not None
                row.status = TaskStatus.FAILED

    page = request(app, "GET", "/api/tasks?page=2&page_size=10")
    filtered = request(
        app,
        "GET",
        "/api/tasks?page=1&page_size=10&status=failed&query=%E5%88%86%E9%A1%B5",
    )

    assert page.status_code == 200
    assert len(page.json()["items"]) == 2
    assert page.json()["total"] == 12
    assert page.json()["total_pages"] == 2
    assert filtered.status_code == 200
    assert [item["video_id"] for item in filtered.json()["items"]] == [
        "douyin-10"
    ]


def test_delete_task_endpoint_accepts_idle_tasks(tmp_path: Path) -> None:
    app, _repository, task_id, _executor = prepare_app(tmp_path)

    deleted = request(app, "DELETE", f"/api/tasks/{task_id}")

    assert deleted.status_code == 204
    assert request(app, "GET", "/api/tasks").json()["items"] == []


def test_task_control_endpoints_delegate_to_executor(tmp_path: Path) -> None:
    app, repository, task_id, executor = prepare_app(tmp_path)

    started = request(app, "POST", f"/api/tasks/{task_id}/start")
    assert started.status_code == 202
    assert started.json() == {"accepted": True, "task_id": task_id}

    repository.command(task_id, TaskCommand.START)
    paused = request(app, "POST", f"/api/tasks/{task_id}/pause")
    cancelled = request(app, "POST", f"/api/tasks/{task_id}/cancel")
    assert paused.status_code == cancelled.status_code == 202
    assert executor.events == [
        f"submit:{task_id}",
        f"pause:{task_id}",
        f"cancel:{task_id}",
    ]


def test_paused_start_and_failed_retry_reschedule_task(tmp_path: Path) -> None:
    app, repository, task_id, executor = prepare_app(tmp_path)
    repository.command(task_id, TaskCommand.START)
    repository.command(task_id, TaskCommand.PAUSE)

    resumed = request(app, "POST", f"/api/tasks/{task_id}/start")
    assert resumed.status_code == 202
    assert executor.events == [f"resume:{task_id}"]

    repository.command(task_id, TaskCommand.RESUME)
    repository.command(task_id, TaskCommand.FAIL, error_message="temporary")
    retried = request(app, "POST", f"/api/tasks/{task_id}/retry")
    assert retried.status_code == 202
    assert executor.events[-1] == f"retry:{task_id}"


def test_task_control_reports_missing_and_invalid_transition(tmp_path: Path) -> None:
    app, _repository, task_id, _executor = prepare_app(tmp_path)

    missing = request(app, "POST", "/api/tasks/9999/cancel")
    invalid = request(app, "POST", f"/api/tasks/{task_id}/pause")

    assert missing.status_code == 404
    assert invalid.status_code == 409
    assert "cannot" in invalid.json()["detail"]


def test_batch_control_isolates_invalid_tasks(tmp_path: Path) -> None:
    app, repository, first_id, executor = prepare_app(tmp_path)
    settings = Settings(project_root=tmp_path)
    engine = create_sqlite_engine(settings.database_path)
    factory = sessionmaker(engine, expire_on_commit=False, class_=Session)
    with factory.begin() as session:
        video = Video(
            platform=Platform.DOUYIN,
            platform_video_id="1234567890",
            title="第二个视频",
            url="https://www.douyin.com/video/1234567890",
        )
        session.add(video)
        session.flush()
        second_video_id = video.id
    second_id = repository.create(second_video_id).id
    repository.command(second_id, TaskCommand.START)

    response = request(
        app,
        "POST",
        f"/api/task-batches/start?ids={first_id},{second_id},9999",
    )

    assert response.status_code == 202
    body = response.json()
    assert body["succeeded"] == [first_id]
    assert [item["id"] for item in body["failed"]] == [second_id, 9999]
    assert executor.events == [f"submit:{first_id}"]
    assert repository.get(first_id).status is TaskStatus.WAITING
    assert repository.get(second_id).status is TaskStatus.PROCESSING

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from app.core.config import Settings
from app.db.base import Base
from app.db.models import TranscriptionTask, Video
from app.db.session import create_sqlite_engine
from app.db.types import Platform
from app.main import create_app
from sqlalchemy.orm import Session, sessionmaker


class IdleExecutor:
    def shutdown(self, wait: bool = True) -> None:
        return None


def prepare_app(tmp_path: Path) -> tuple[object, int]:
    settings = Settings(project_root=tmp_path)
    engine = create_sqlite_engine(settings.database_path)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False, class_=Session)
    with factory.begin() as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id="BV-transcript",
            url="https://www.bilibili.com/video/BV1xx411c7mD",
        )
        session.add(video)
        session.flush()
        task = TranscriptionTask(video_id=video.id)
        session.add(task)
        session.flush()
        task_id = task.id
    return create_app(project_root=tmp_path, task_executor=IdleExecutor()), task_id


def request(
    app: object, method: str, path: str, payload: dict[str, object] | None = None
) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)  # type: ignore[arg-type]
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, json=payload)

    return asyncio.run(send())


def test_detail_and_manual_optimized_text_endpoints(tmp_path: Path) -> None:
    app, task_id = prepare_app(tmp_path)

    empty = request(app, "GET", f"/api/tasks/{task_id}/transcript")
    saved = request(
        app,
        "PUT",
        f"/api/tasks/{task_id}/transcript/optimized",
        {"text": "  手工优化稿  "},
    )
    detail = request(app, "GET", f"/api/tasks/{task_id}/transcript")

    assert empty.status_code == 200
    assert empty.json()["optimized"] == {
        "summary": None,
        "chapters": [],
        "article": None,
        "available": False,
        "legacy": False,
    }
    assert saved.status_code == 200
    assert saved.json() == {"text": "手工优化稿"}
    assert detail.json()["optimized"] == {
        "summary": None,
        "chapters": [],
        "article": "手工优化稿",
        "available": True,
        "legacy": True,
    }


def test_transcript_endpoints_validate_payload_and_missing_task(tmp_path: Path) -> None:
    app, task_id = prepare_app(tmp_path)

    missing = request(app, "GET", "/api/tasks/9999/transcript")
    wrong_type = request(
        app,
        "PUT",
        f"/api/tasks/{task_id}/transcript/optimized",
        {"text": 123},
    )
    too_long = request(
        app,
        "PUT",
        f"/api/tasks/{task_id}/transcript/optimized",
        {"text": "字" * 2_000_001},
    )

    assert missing.status_code == 404
    assert wrong_type.status_code == 422
    assert too_long.status_code == 422

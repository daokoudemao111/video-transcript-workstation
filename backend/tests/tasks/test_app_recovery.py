import asyncio
from pathlib import Path

from app.db.base import Base
from app.db.models import TranscriptionTask, Video
from app.db.session import create_sqlite_engine
from app.db.types import Platform, TaskStatus
from app.main import create_app
from sqlalchemy.orm import Session


def test_application_startup_recovers_interrupted_task(tmp_path: Path) -> None:
    database = tmp_path / ".runtime" / "database" / "app.db"
    engine = create_sqlite_engine(database)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id="BV-restart",
            url="https://b.test/BV-restart",
        )
        video.tasks.append(TranscriptionTask(status=TaskStatus.PROCESSING))
        session.add(video)
        session.commit()
        task_id = video.tasks[0].id
    engine.dispose()

    app = create_app(project_root=tmp_path)

    async def run_lifespan() -> None:
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(run_lifespan())

    verification_engine = create_sqlite_engine(database)
    with Session(verification_engine) as session:
        recovered = session.get(TranscriptionTask, task_id)
        assert recovered is not None
        assert recovered.status is TaskStatus.FAILED
        assert recovered.error_message == "上次处理被异常中断，请重试"
        assert [event.event_type for event in recovered.events] == ["fail"]
    verification_engine.dispose()


def test_application_owned_executor_is_closed_on_shutdown(tmp_path: Path) -> None:
    database = tmp_path / ".runtime" / "database" / "app.db"
    Base.metadata.create_all(create_sqlite_engine(database))
    app = create_app(project_root=tmp_path)
    executor = app.state.task_executor

    async def run_lifespan() -> None:
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(run_lifespan())

    assert executor._closed is True

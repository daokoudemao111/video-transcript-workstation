from pathlib import Path

from app.db.base import Base
from app.db.models import TaskEvent, Video
from app.db.session import create_sqlite_engine
from app.db.types import Platform, TaskStatus
from app.tasks.repository import TaskRepository
from app.tasks.state_machine import TaskCommand
from sqlalchemy.orm import Session, sessionmaker


def make_repository(database: Path) -> tuple[TaskRepository, sessionmaker[Session]]:
    engine = create_sqlite_engine(database)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    return TaskRepository(factory), factory


def add_video(
    factory: sessionmaker[Session],
    platform_id: str = "BV1",
    *,
    title: str | None = None,
    author: str | None = None,
) -> int:
    with factory.begin() as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id=platform_id,
            title=title,
            author=author,
            url=f"https://b.test/{platform_id}",
        )
        session.add(video)
        session.flush()
        return video.id


def test_create_reuses_existing_task_for_video(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "dedupe.db")
    video_id = add_video(factory)

    first = repository.create(video_id)
    second = repository.create(video_id)

    assert second.id == first.id
    assert [item.id for item in repository.list()] == [first.id]


def test_command_persists_status_retry_count_and_ordered_events(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "events.db")
    task = repository.create(add_video(factory))

    repository.command(task.id, TaskCommand.START)
    repository.command(task.id, TaskCommand.FAIL, error_message="network unavailable")
    retried = repository.command(task.id, TaskCommand.RETRY)

    assert retried.status is TaskStatus.WAITING
    assert retried.retry_count == 1
    assert retried.error_message is None
    assert [event.event_type for event in repository.list_events(task.id)] == [
        "created",
        "start",
        "fail",
        "retry",
    ]


def test_recover_processing_tasks_as_actionable_failures(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "recover.db")
    processing = repository.create(add_video(factory, "BV-processing"))
    waiting = repository.create(add_video(factory, "BV-waiting"))
    repository.command(processing.id, TaskCommand.START)

    with factory.begin() as session:
        stale = session.get(type(processing), processing.id)
        assert stale is not None
        stale.error_message = "last checkpoint detail"
        stale.pause_requested = True
        stale.cancel_requested = True

    assert repository.recover_processing() == 1
    recovered = repository.get(processing.id)
    assert recovered.status is TaskStatus.FAILED
    assert recovered.error_message == "上次处理被异常中断，请重试"
    assert recovered.pause_requested is False
    assert recovered.cancel_requested is False
    assert repository.get(waiting.id).status is TaskStatus.WAITING

    with factory() as session:
        recovery_events = session.query(TaskEvent).filter_by(event_type="fail").all()
        assert [event.task_id for event in recovery_events] == [processing.id]
        assert recovery_events[0].message == "上次处理被异常中断，请重试"


def test_resume_preserves_progress_but_retry_resets_attempt(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "resume-progress.db")
    task = repository.create(add_video(factory, "BV-resume"))
    repository.command(task.id, TaskCommand.START)
    repository.update_progress(task.id, stage="download", progress=0.10)
    repository.request_pause(task.id)
    repository.command(task.id, TaskCommand.PAUSE)
    repository.command(task.id, TaskCommand.RESUME)

    repository.update_progress(task.id, stage="preflight", progress=0.02)

    resumed = repository.get(task.id)
    assert resumed.progress == 0.10
    assert resumed.current_stage == "download"

    repository.command(task.id, TaskCommand.FAIL, error_message="旧错误")
    retried = repository.command(task.id, TaskCommand.RETRY)
    assert retried.progress == 0.0
    assert retried.current_stage is None
    assert retried.error_message is None
    assert retried.retry_count == 1


def test_list_page_returns_requested_slice_and_totals(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "pagination.db")
    for index in range(12):
        repository.create(add_video(factory, f"BV-{index:02d}"))

    page = repository.list_page(page=2, page_size=10)

    assert [item.video.platform_video_id for item in page.items] == [
        "BV-10",
        "BV-11",
    ]
    assert page.page == 2
    assert page.page_size == 10
    assert page.total == 12
    assert page.total_pages == 2


def test_list_page_filters_status_and_searches_title_or_author(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "filters.db")
    first = repository.create(
        add_video(factory, "BV-title", title="厨房里的科学", author="小王")
    )
    second = repository.create(
        add_video(factory, "BV-author", title="旅行记录", author="科学老师")
    )
    repository.create(add_video(factory, "BV-other", title="无关视频", author="小李"))
    with factory.begin() as session:
        failed = session.get(type(first), first.id)
        succeeded = session.get(type(second), second.id)
        assert failed is not None and succeeded is not None
        failed.status = TaskStatus.FAILED
        succeeded.status = TaskStatus.SUCCEEDED

    failed_page = repository.list_page(
        page=1, page_size=10, status=TaskStatus.FAILED
    )
    search_page = repository.list_page(page=1, page_size=10, query=" 科学 ")

    assert [item.task.id for item in failed_page.items] == [first.id]
    assert [item.task.id for item in search_page.items] == [first.id, second.id]
    assert search_page.total == 2

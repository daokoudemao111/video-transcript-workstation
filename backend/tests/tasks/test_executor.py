import threading
import time
from collections.abc import Callable
from pathlib import Path

from app.db.base import Base
from app.db.models import Video
from app.db.session import create_sqlite_engine
from app.db.types import Platform, TaskStatus
from app.tasks.executor import LocalTaskExecutor, TaskContext, TaskPaused
from app.tasks.repository import TaskRepository
from app.tasks.state_machine import TaskCommand
from sqlalchemy.orm import Session, sessionmaker


def make_repository(database: Path) -> tuple[TaskRepository, sessionmaker[Session]]:
    engine = create_sqlite_engine(database)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    return TaskRepository(factory), factory


def add_task(
    repository: TaskRepository, factory: sessionmaker[Session], platform_id: str
) -> int:
    with factory.begin() as session:
        video = Video(
            platform=Platform.BILIBILI,
            platform_video_id=platform_id,
            url=f"https://b.test/{platform_id}",
        )
        session.add(video)
        session.flush()
        video_id = video.id
    return repository.create(video_id).id


def wait_until(predicate: Callable[[], bool], timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition was not reached before timeout")


def test_one_failure_does_not_block_other_waiting_tasks(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "isolation.db")
    failed_id = add_task(repository, factory, "BV-fail")
    success_id = add_task(repository, factory, "BV-success")

    def handler(context: TaskContext) -> None:
        if context.task_id == failed_id:
            raise RuntimeError("decoder failed")
        context.checkpoint("metadata", 0.5)

    executor = LocalTaskExecutor(repository, handler, max_workers=2)
    assert executor.start_all() == 2
    executor.shutdown()

    failed = repository.get(failed_id)
    succeeded = repository.get(success_id)
    assert failed.status is TaskStatus.FAILED
    assert failed.error_message == "decoder failed"
    assert succeeded.status is TaskStatus.SUCCEEDED
    assert succeeded.progress == 1.0


def test_processing_task_pauses_at_checkpoint_and_resumes(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "pause.db")
    task_id = add_task(repository, factory, "BV-pause")
    entered = threading.Event()
    continue_to_checkpoint = threading.Event()
    calls = 0

    def handler(context: TaskContext) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            context.checkpoint("download", 0.2)
            entered.set()
            assert continue_to_checkpoint.wait(2)
        context.checkpoint("asr", 0.7)

    executor = LocalTaskExecutor(repository, handler, max_workers=1)
    executor.submit(task_id)
    assert entered.wait(2)
    executor.pause(task_id)
    continue_to_checkpoint.set()
    wait_until(lambda: repository.get(task_id).status is TaskStatus.PAUSED)

    executor.resume(task_id)
    executor.shutdown()

    task = repository.get(task_id)
    assert task.status is TaskStatus.SUCCEEDED
    assert task.current_stage == "asr"
    assert calls == 2


def test_processing_task_cancels_at_checkpoint(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "cancel.db")
    task_id = add_task(repository, factory, "BV-cancel")
    entered = threading.Event()
    continue_to_checkpoint = threading.Event()

    def handler(context: TaskContext) -> None:
        entered.set()
        assert continue_to_checkpoint.wait(2)
        context.checkpoint("audio", 0.3)

    executor = LocalTaskExecutor(repository, handler, max_workers=1)
    executor.submit(task_id)
    assert entered.wait(2)
    executor.cancel(task_id)
    continue_to_checkpoint.set()
    executor.shutdown()

    assert repository.get(task_id).status is TaskStatus.CANCELLED


def test_failed_task_can_retry_without_restarting_executor(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "retry.db")
    task_id = add_task(repository, factory, "BV-retry")
    calls = 0

    def handler(context: TaskContext) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("temporary failure")
        context.checkpoint("retry", 0.8)

    executor = LocalTaskExecutor(repository, handler, max_workers=1)
    executor.submit(task_id)
    wait_until(lambda: repository.get(task_id).status is TaskStatus.FAILED)
    executor.retry(task_id)
    executor.shutdown()

    task = repository.get(task_id)
    assert task.status is TaskStatus.SUCCEEDED
    assert task.retry_count == 1
    assert calls == 2


def test_interruption_check_is_read_only_until_checkpoint(tmp_path: Path) -> None:
    repository, factory = make_repository(tmp_path / "interrupt.db")
    task_id = add_task(repository, factory, "BV-interrupt")
    repository.command(task_id, TaskCommand.START)
    context = TaskContext(task_id, repository)

    assert context.interruption_requested() is False
    repository.request_pause(task_id)
    assert context.interruption_requested() is True
    assert repository.get(task_id).status is TaskStatus.PROCESSING

    try:
        context.checkpoint("download", 0.18)
    except TaskPaused:
        pass
    assert repository.get(task_id).status is TaskStatus.PAUSED

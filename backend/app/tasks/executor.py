from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock

from app.db.types import TaskStatus
from app.tasks.repository import TaskRepository
from app.tasks.state_machine import TaskCommand


class TaskPaused(Exception):
    pass


class TaskCancelled(Exception):
    pass


class TaskContext:
    def __init__(self, task_id: int, repository: TaskRepository) -> None:
        self.task_id = task_id
        self._repository = repository

    def checkpoint(self, stage: str, progress: float) -> None:
        pause_requested, cancel_requested = self._repository.control_flags(self.task_id)
        if cancel_requested:
            self._repository.command(self.task_id, TaskCommand.CANCEL)
            raise TaskCancelled
        if pause_requested:
            self._repository.command(self.task_id, TaskCommand.PAUSE)
            raise TaskPaused
        self._repository.update_progress(
            self.task_id, stage=stage, progress=progress
        )

    def interruption_requested(self) -> bool:
        pause_requested, cancel_requested = self._repository.control_flags(self.task_id)
        return pause_requested or cancel_requested


TaskHandler = Callable[[TaskContext], None]


class LocalTaskExecutor:
    def __init__(
        self,
        repository: TaskRepository,
        handler: TaskHandler,
        *,
        max_workers: int = 2,
    ) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be at least 1")
        self._repository = repository
        self._handler = handler
        self._pool = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="transcription-task"
        )
        self._futures: dict[int, Future[None]] = {}
        self._lock = Lock()
        self._closed = False

    def submit(self, task_id: int) -> Future[None]:
        return self._schedule(task_id, start=True)

    def start_all(self) -> int:
        tasks = self._repository.list(TaskStatus.WAITING)
        for task in tasks:
            self.submit(task.id)
        return len(tasks)

    def pause(self, task_id: int) -> None:
        self._repository.request_pause(task_id)

    def resume(self, task_id: int) -> Future[None]:
        self._wait_for_idle(task_id)
        self._repository.command(task_id, TaskCommand.RESUME)
        return self._schedule(task_id, start=False)

    def cancel(self, task_id: int) -> None:
        task = self._repository.get(task_id)
        if task.status is TaskStatus.PROCESSING:
            self._repository.request_cancel(task_id)
        else:
            self._repository.command(task_id, TaskCommand.CANCEL)

    def retry(self, task_id: int) -> Future[None]:
        self._wait_for_idle(task_id)
        self._repository.command(task_id, TaskCommand.RETRY)
        return self.submit(task_id)

    def stop_for_deletion(self, task_id: int) -> None:
        task = self._repository.get(task_id)
        if task.status is TaskStatus.PROCESSING:
            self._repository.request_cancel(task_id)
            self._wait_for_idle(task_id)
        if self._repository.get(task_id).status is TaskStatus.PROCESSING:
            raise RuntimeError("任务仍在处理中")

    def shutdown(self, wait: bool = True) -> None:
        with self._lock:
            self._closed = True
        self._pool.shutdown(wait=wait)

    def _schedule(self, task_id: int, *, start: bool) -> Future[None]:
        with self._lock:
            if self._closed:
                raise RuntimeError("Task executor is shut down")
            existing = self._futures.get(task_id)
            if existing is not None and not existing.done():
                return existing
            future = self._pool.submit(self._run, task_id, start)
            self._futures[task_id] = future
            return future

    def _wait_for_idle(self, task_id: int) -> None:
        with self._lock:
            future = self._futures.get(task_id)
        if future is not None:
            future.result()

    def _run(self, task_id: int, start: bool) -> None:
        try:
            task = self._repository.get(task_id)
            if start:
                if task.status is TaskStatus.CANCELLED:
                    return
                self._repository.command(task_id, TaskCommand.START)
            self._handler(TaskContext(task_id, self._repository))
        except (TaskPaused, TaskCancelled):
            return
        # The executor boundary must isolate arbitrary handler failures per task.
        except Exception as error:  # noqa: BLE001
            current = self._repository.get(task_id)
            if current.status is TaskStatus.PROCESSING:
                message = str(error).strip() or type(error).__name__
                self._repository.command(
                    task_id, TaskCommand.FAIL, error_message=message[:2000]
                )
            return

        current = self._repository.get(task_id)
        if current.status is TaskStatus.PROCESSING:
            self._repository.command(task_id, TaskCommand.SUCCEED)

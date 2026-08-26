from __future__ import annotations

from concurrent.futures import Future
from typing import ClassVar, Protocol

from app.db.types import TaskStatus
from app.tasks.repository import TaskRepository
from app.tasks.state_machine import InvalidTaskTransition


class TaskExecutor(Protocol):
    def submit(self, task_id: int) -> Future[None] | None: ...

    def resume(self, task_id: int) -> Future[None] | None: ...

    def pause(self, task_id: int) -> None: ...

    def cancel(self, task_id: int) -> None: ...

    def retry(self, task_id: int) -> Future[None] | None: ...

    def shutdown(self, wait: bool = True) -> None: ...


class TaskController:
    _START_MESSAGES: ClassVar[dict[TaskStatus, str]] = {
        TaskStatus.FAILED: '该任务已失败，请点击任务右侧的“重试”按钮。',
        TaskStatus.PROCESSING: '该任务正在处理中，请等待完成。',
        TaskStatus.SUCCEEDED: '该任务已经完成，无需再次开始。',
        TaskStatus.CANCELLED: '该任务已取消，可以删除后重新导入。',
    }
    def __init__(self, repository: TaskRepository, executor: TaskExecutor) -> None:
        self._repository = repository
        self._executor = executor

    def start(self, task_id: int) -> None:
        status = self._repository.get(task_id).status
        if status is TaskStatus.WAITING:
            self._executor.submit(task_id)
            return
        if status is TaskStatus.PAUSED:
            self._executor.resume(task_id)
            return
        self._invalid(status, "START")

    def pause(self, task_id: int) -> None:
        status = self._repository.get(task_id).status
        if status is not TaskStatus.PROCESSING:
            self._invalid(status, "PAUSE")
        self._executor.pause(task_id)

    def cancel(self, task_id: int) -> None:
        status = self._repository.get(task_id).status
        if status not in {TaskStatus.WAITING, TaskStatus.PROCESSING, TaskStatus.PAUSED}:
            self._invalid(status, "CANCEL")
        self._executor.cancel(task_id)

    def retry(self, task_id: int) -> None:
        status = self._repository.get(task_id).status
        if status is not TaskStatus.FAILED:
            self._invalid(status, "RETRY")
        self._executor.retry(task_id)

    @staticmethod
    def _invalid(status: TaskStatus, command: str) -> None:
        if command == "START" and status in TaskController._START_MESSAGES:
            raise InvalidTaskTransition(TaskController._START_MESSAGES[status])
        raise InvalidTaskTransition(
            f"Task is {status.value}; cannot apply {command}"
        )

from collections.abc import Sequence
from dataclasses import dataclass
from math import ceil

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import TaskEvent, TranscriptionTask, Video
from app.db.types import TaskStatus
from app.tasks.state_machine import TaskCommand, transition


class TaskNotFoundError(LookupError):
    pass


class TaskListItem:
    def __init__(self, task: TranscriptionTask, video: Video) -> None:
        self.task = task
        self.video = video


@dataclass(frozen=True, slots=True)
class TaskPage:
    items: list[TaskListItem]
    page: int
    page_size: int
    total: int
    total_pages: int


class TaskRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create(self, video_id: int) -> TranscriptionTask:
        with self._session_factory.begin() as session:
            existing = session.scalar(
                select(TranscriptionTask).where(TranscriptionTask.video_id == video_id)
            )
            if existing is not None:
                return existing
            task = TranscriptionTask(video_id=video_id, status=TaskStatus.WAITING)
            session.add(task)
            session.flush()
            session.add(TaskEvent(task_id=task.id, event_type="created"))
            return task

    def get(self, task_id: int) -> TranscriptionTask:
        with self._session_factory() as session:
            return self._get_required(session, task_id)

    def list(self, status: TaskStatus | None = None) -> Sequence[TranscriptionTask]:
        statement = select(TranscriptionTask).order_by(TranscriptionTask.id)
        if status is not None:
            statement = statement.where(TranscriptionTask.status == status)
        with self._session_factory() as session:
            return list(session.scalars(statement))

    def list_with_videos(self) -> Sequence[TaskListItem]:
        statement = (
            select(TranscriptionTask, Video)
            .join(Video, Video.id == TranscriptionTask.video_id)
            .order_by(TranscriptionTask.id)
        )
        with self._session_factory() as session:
            return [TaskListItem(task, video) for task, video in session.execute(statement)]

    def list_page(
        self,
        *,
        page: int,
        page_size: int,
        status: TaskStatus | None = None,
        query: str | None = None,
    ) -> TaskPage:
        if page < 1:
            raise ValueError("page must be at least 1")
        if page_size < 1:
            raise ValueError("page_size must be at least 1")

        filters = []
        if status is not None:
            filters.append(TranscriptionTask.status == status)
        normalized_query = (query or "").strip().lower()
        if normalized_query:
            pattern = f"%{normalized_query}%"
            filters.append(
                or_(
                    func.lower(Video.title).like(pattern),
                    func.lower(Video.author).like(pattern),
                )
            )

        statement = (
            select(TranscriptionTask, Video)
            .join(Video, Video.id == TranscriptionTask.video_id)
            .where(*filters)
            .order_by(TranscriptionTask.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        count_statement = (
            select(func.count())
            .select_from(TranscriptionTask)
            .join(Video, Video.id == TranscriptionTask.video_id)
            .where(*filters)
        )
        with self._session_factory() as session:
            total = int(session.scalar(count_statement) or 0)
            items = [TaskListItem(task, video) for task, video in session.execute(statement)]
        return TaskPage(
            items=items,
            page=page,
            page_size=page_size,
            total=total,
            total_pages=ceil(total / page_size) if total else 0,
        )

    def list_events(self, task_id: int) -> Sequence[TaskEvent]:
        statement = (
            select(TaskEvent)
            .where(TaskEvent.task_id == task_id)
            .order_by(TaskEvent.id)
        )
        with self._session_factory() as session:
            return list(session.scalars(statement))

    def command(
        self,
        task_id: int,
        command: TaskCommand,
        *,
        error_message: str | None = None,
    ) -> TranscriptionTask:
        with self._session_factory.begin() as session:
            task = self._get_required(session, task_id)
            task.status = transition(task.status, command)
            if command is TaskCommand.RETRY:
                task.retry_count += 1
                task.error_message = None
                task.progress = 0.0
                task.current_stage = None
                task.pause_requested = False
                task.cancel_requested = False
            elif command is TaskCommand.FAIL:
                task.error_message = error_message
            elif command is TaskCommand.START:
                task.pause_requested = False
                task.cancel_requested = False
            elif command is TaskCommand.PAUSE:
                task.pause_requested = False
            elif command is TaskCommand.CANCEL:
                task.pause_requested = False
                task.cancel_requested = False
            elif command is TaskCommand.SUCCEED:
                task.progress = 1.0
            session.add(
                TaskEvent(
                    task_id=task.id,
                    event_type=command.value,
                    message=error_message,
                )
            )
            return task

    def recover_processing(self) -> int:
        with self._session_factory.begin() as session:
            tasks = list(
                session.scalars(
                    select(TranscriptionTask).where(
                        TranscriptionTask.status == TaskStatus.PROCESSING
                    )
                )
            )
            for task in tasks:
                message = "上次处理被异常中断，请重试"
                task.status = transition(task.status, TaskCommand.FAIL)
                task.error_message = message
                task.pause_requested = False
                task.cancel_requested = False
                session.add(
                    TaskEvent(
                        task_id=task.id,
                        event_type="fail",
                        message=message,
                    )
                )
            return len(tasks)

    def update_progress(
        self, task_id: int, *, stage: str, progress: float
    ) -> TranscriptionTask:
        if not 0.0 <= progress <= 1.0:
            raise ValueError("Task progress must be between 0.0 and 1.0")
        with self._session_factory.begin() as session:
            task = self._get_required(session, task_id)
            if progress < task.progress:
                return task
            task.current_stage = stage
            task.progress = progress
            return task

    def request_pause(self, task_id: int) -> None:
        with self._session_factory.begin() as session:
            task = self._get_required(session, task_id)
            if task.status is not TaskStatus.PROCESSING:
                raise ValueError("Only a processing task can request pause")
            task.pause_requested = True

    def request_cancel(self, task_id: int) -> None:
        with self._session_factory.begin() as session:
            task = self._get_required(session, task_id)
            if task.status is not TaskStatus.PROCESSING:
                raise ValueError("Only a processing task can request cancellation")
            task.cancel_requested = True

    def control_flags(self, task_id: int) -> tuple[bool, bool]:
        with self._session_factory() as session:
            task = self._get_required(session, task_id)
            return task.pause_requested, task.cancel_requested

    @staticmethod
    def _get_required(session: Session, task_id: int) -> TranscriptionTask:
        task = session.get(TranscriptionTask, task_id)
        if task is None:
            raise TaskNotFoundError(f"Task {task_id} was not found")
        return task

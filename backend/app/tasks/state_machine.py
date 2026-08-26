from enum import Enum

from app.db.types import TaskStatus


class TaskCommand(str, Enum):
    START = "start"
    PAUSE = "pause"
    RESUME = "resume"
    SUCCEED = "succeed"
    FAIL = "fail"
    CANCEL = "cancel"
    RETRY = "retry"
    RECOVER = "recover"


class InvalidTaskTransition(ValueError):
    pass


_TRANSITIONS = {
    (TaskStatus.WAITING, TaskCommand.START): TaskStatus.PROCESSING,
    (TaskStatus.WAITING, TaskCommand.CANCEL): TaskStatus.CANCELLED,
    (TaskStatus.PROCESSING, TaskCommand.PAUSE): TaskStatus.PAUSED,
    (TaskStatus.PROCESSING, TaskCommand.SUCCEED): TaskStatus.SUCCEEDED,
    (TaskStatus.PROCESSING, TaskCommand.FAIL): TaskStatus.FAILED,
    (TaskStatus.PROCESSING, TaskCommand.CANCEL): TaskStatus.CANCELLED,
    (TaskStatus.PROCESSING, TaskCommand.RECOVER): TaskStatus.WAITING,
    (TaskStatus.PAUSED, TaskCommand.RESUME): TaskStatus.PROCESSING,
    (TaskStatus.PAUSED, TaskCommand.CANCEL): TaskStatus.CANCELLED,
    (TaskStatus.FAILED, TaskCommand.RETRY): TaskStatus.WAITING,
}


def transition(current: TaskStatus, command: TaskCommand) -> TaskStatus:
    try:
        return _TRANSITIONS[(current, command)]
    except KeyError as error:
        raise InvalidTaskTransition(
            f"Task is {current.value}; cannot apply {command.name}"
        ) from error

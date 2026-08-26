import pytest
from app.db.types import TaskStatus
from app.tasks.state_machine import (
    InvalidTaskTransition,
    TaskCommand,
    transition,
)


@pytest.mark.parametrize(
    ("current", "command", "expected"),
    [
        (TaskStatus.WAITING, TaskCommand.START, TaskStatus.PROCESSING),
        (TaskStatus.PROCESSING, TaskCommand.PAUSE, TaskStatus.PAUSED),
        (TaskStatus.PAUSED, TaskCommand.RESUME, TaskStatus.PROCESSING),
        (TaskStatus.PROCESSING, TaskCommand.SUCCEED, TaskStatus.SUCCEEDED),
        (TaskStatus.PROCESSING, TaskCommand.FAIL, TaskStatus.FAILED),
        (TaskStatus.PROCESSING, TaskCommand.CANCEL, TaskStatus.CANCELLED),
        (TaskStatus.FAILED, TaskCommand.RETRY, TaskStatus.WAITING),
        (TaskStatus.PROCESSING, TaskCommand.RECOVER, TaskStatus.WAITING),
    ],
)
def test_transition_accepts_valid_command(
    current: TaskStatus, command: TaskCommand, expected: TaskStatus
) -> None:
    assert transition(current, command) is expected


def test_transition_rejects_cancelling_succeeded_task() -> None:
    with pytest.raises(InvalidTaskTransition, match="succeeded.*CANCEL"):
        transition(TaskStatus.SUCCEEDED, TaskCommand.CANCEL)

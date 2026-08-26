import threading

from app.tasks.gpu_lock import GpuExclusiveLock


def test_gpu_lock_allows_only_one_holder_at_a_time() -> None:
    gpu_lock = GpuExclusiveLock()
    first_entered = threading.Event()
    release_first = threading.Event()
    second_entered = threading.Event()
    order: list[str] = []

    def first_user() -> None:
        with gpu_lock.acquire():
            order.append("first-enter")
            first_entered.set()
            assert release_first.wait(2)
            order.append("first-exit")

    def second_user() -> None:
        assert first_entered.wait(2)
        with gpu_lock.acquire():
            order.append("second-enter")
            second_entered.set()

    first = threading.Thread(target=first_user)
    second = threading.Thread(target=second_user)
    first.start()
    second.start()

    assert first_entered.wait(2)
    assert not second_entered.wait(0.1)
    release_first.set()
    assert second_entered.wait(2)
    first.join(2)
    second.join(2)

    assert order == ["first-enter", "first-exit", "second-enter"]

from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock


class GpuExclusiveLock:
    def __init__(self) -> None:
        self._lock = Lock()

    @contextmanager
    def acquire(self, timeout: float | None = None) -> Iterator[None]:
        acquired = (
            self._lock.acquire()
            if timeout is None
            else self._lock.acquire(timeout=timeout)
        )
        if not acquired:
            raise TimeoutError("Timed out waiting for exclusive GPU access")
        try:
            yield
        finally:
            self._lock.release()

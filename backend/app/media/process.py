from __future__ import annotations

import codecs
import locale
import os
import re
import signal
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO


@dataclass(frozen=True, slots=True)
class ProcessResult:
    stdout: str
    stderr: str
    exit_code: int


class ProcessExecutionError(RuntimeError):
    def __init__(self, stage: str, exit_code: int, stderr: str) -> None:
        self.stage = stage
        self.exit_code = exit_code
        self.stderr = stderr
        detail = stderr.strip() or "no error details"
        super().__init__(f"{stage} failed with exit code {exit_code}: {detail}")


class ProcessCancelledError(RuntimeError):
    pass


class ProcessTimeoutError(RuntimeError):
    def __init__(self, stage: str, timeout_seconds: float) -> None:
        self.stage = stage
        self.timeout_seconds = timeout_seconds
        super().__init__(f"{stage} timed out after {timeout_seconds:g} seconds")


class ProcessInactivityError(RuntimeError):
    def __init__(self, stage: str, inactivity_seconds: float) -> None:
        self.stage = stage
        self.inactivity_seconds = inactivity_seconds
        super().__init__(
            f"{stage} produced no output for {inactivity_seconds:g} seconds"
        )


class _BoundedTextBuffer:
    _MARKER = "...<truncated>"

    def __init__(self, limit: int) -> None:
        capacity = limit - len(self._MARKER)
        self.head_limit = capacity // 2
        self.tail_limit = capacity - self.head_limit
        self.head = ""
        self.tail: deque[str] = deque()
        self.tail_size = 0
        self.total_size = 0
        self.last_activity = time.monotonic()

    def append(self, value: str) -> None:
        self.last_activity = time.monotonic()
        self.total_size += len(value)
        if len(self.head) < self.head_limit:
            remaining = self.head_limit - len(self.head)
            self.head += value[:remaining]
            value = value[remaining:]
        if not value:
            return
        self.tail.append(value)
        self.tail_size += len(value)
        while self.tail_size > self.tail_limit and self.tail:
            excess = self.tail_size - self.tail_limit
            first = self.tail[0]
            if len(first) <= excess:
                self.tail.popleft()
                self.tail_size -= len(first)
            else:
                self.tail[0] = first[excess:]
                self.tail_size -= excess

    def value(self) -> str:
        tail = "".join(self.tail)
        if self.total_size <= self.head_limit + self.tail_limit:
            return f"{self.head}{tail}"
        return f"{self.head}{self._MARKER}{tail}"


class ProcessRunner:
    def __init__(
        self,
        *,
        poll_interval: float = 0.1,
        terminate_timeout: float = 3.0,
        stdout_limit: int = 1_000_000,
        stderr_limit: int = 2_000,
    ) -> None:
        if (
            poll_interval <= 0
            or terminate_timeout <= 0
            or stdout_limit < 20
            or stderr_limit < 20
        ):
            raise ValueError("process runner limits must be positive")
        self.poll_interval = poll_interval
        self.terminate_timeout = terminate_timeout
        self.stdout_limit = stdout_limit
        self.stderr_limit = stderr_limit

    def run(
        self,
        arguments: Sequence[str],
        *,
        stage: str,
        cancel_requested: Callable[[], bool] | None = None,
        sensitive_values: Sequence[str] = (),
        cwd: Path | None = None,
        timeout_seconds: float | None = None,
        inactivity_timeout_seconds: float | None = None,
    ) -> ProcessResult:
        if isinstance(arguments, (str, bytes)):
            raise TypeError("external programs require an argument array, not a shell command string")
        if not arguments or any(not isinstance(argument, str) for argument in arguments):
            raise TypeError("external programs require a non-empty string argument array")
        if timeout_seconds is not None and timeout_seconds <= 0:
            raise ValueError("process timeout must be positive")
        if inactivity_timeout_seconds is not None and inactivity_timeout_seconds <= 0:
            raise ValueError("process inactivity timeout must be positive")

        platform_options: dict[str, object]
        if os.name == "nt":
            platform_options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        else:
            platform_options = {"start_new_session": True}
        try:
            process = subprocess.Popen(  # type: ignore[arg-type]
                list(arguments),
                cwd=cwd,
                # The desktop watchdog owns stdin; inheriting its actively read
                # Windows pipe can block a child's Python runtime at startup.
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding=locale.getpreferredencoding(do_setlocale=False),
                errors="replace",
                shell=False,
                **platform_options,
            )
        except OSError as error:
            detail = self._sanitize(str(error), sensitive_values, self.stderr_limit)
            raise ProcessExecutionError(stage, -1, detail) from error

        stdout_buffer = _BoundedTextBuffer(self.stdout_limit)
        stderr_buffer = _BoundedTextBuffer(self.stderr_limit)
        readers = [
            threading.Thread(
                target=self._drain,
                args=(process.stdout, stdout_buffer),
                name="process-stdout-reader",
                daemon=True,
            ),
            threading.Thread(
                target=self._drain,
                args=(process.stderr, stderr_buffer),
                name="process-stderr-reader",
                daemon=True,
            ),
        ]
        for reader in readers:
            reader.start()

        cancellation_check = cancel_requested or (lambda: False)
        cancelled = False
        timed_out = False
        inactive = False
        started_at = time.monotonic()
        while process.poll() is None:
            if cancellation_check():
                self._stop(process)
                cancelled = True
                break
            if (
                timeout_seconds is not None
                and time.monotonic() - started_at >= timeout_seconds
            ):
                self._stop(process)
                timed_out = True
                break
            last_activity = max(
                stdout_buffer.last_activity, stderr_buffer.last_activity
            )
            if (
                inactivity_timeout_seconds is not None
                and time.monotonic() - last_activity >= inactivity_timeout_seconds
            ):
                self._stop(process)
                inactive = True
                break
            time.sleep(self.poll_interval)
        process.wait()
        for reader in readers:
            reader.join()

        if cancelled:
            raise ProcessCancelledError(f"{stage} was cancelled")
        if timed_out:
            raise ProcessTimeoutError(stage, timeout_seconds)  # type: ignore[arg-type]
        if inactive:
            raise ProcessInactivityError(
                stage, inactivity_timeout_seconds  # type: ignore[arg-type]
            )
        stdout = stdout_buffer.value()
        stderr = self._sanitize(stderr_buffer.value(), sensitive_values, self.stderr_limit)
        result = ProcessResult(stdout=stdout, stderr=stderr, exit_code=process.returncode)
        if result.exit_code != 0:
            raise ProcessExecutionError(stage, result.exit_code, result.stderr)
        return result

    def _stop(self, process: subprocess.Popen[str]) -> None:
        if os.name == "nt":
            try:
                process.send_signal(signal.CTRL_BREAK_EVENT)
            except OSError:
                process.terminate()
        else:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                return
        try:
            process.wait(timeout=self.terminate_timeout)
            return
        except subprocess.TimeoutExpired:
            pass

        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        try:
            process.wait(timeout=self.terminate_timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    @staticmethod
    def _drain(stream: TextIO | None, buffer: _BoundedTextBuffer) -> None:
        if stream is None:
            return
        try:
            raw_stream = getattr(stream, "buffer", None)
            read_chunk = getattr(raw_stream, "read1", None)
            if callable(read_chunk):
                decoder = codecs.getincrementaldecoder(stream.encoding or "utf-8")(
                    errors=stream.errors or "replace"
                )
                while chunk := read_chunk(4096):
                    buffer.append(decoder.decode(chunk))
                remaining = decoder.decode(b"", final=True)
                if remaining:
                    buffer.append(remaining)
            else:
                while chunk := stream.read(4096):
                    buffer.append(chunk)
        finally:
            stream.close()

    @staticmethod
    def _sanitize(stderr: str, sensitive_values: Sequence[str], limit: int) -> str:
        sanitized = stderr
        for value in sensitive_values:
            if value:
                sanitized = sanitized.replace(value, "<redacted>")
        sanitized = re.sub(r"(?i)bearer\s+[^\s&]+", "Bearer <redacted>", sanitized)
        sanitized = re.sub(
            r"(?i)(api[_-]?key|(?:access|refresh)?[_-]?token|authorization|cookie|client[_-]?secret)([=:\s]+)([^\s&]+)",
            r"\1\2<redacted>",
            sanitized,
        )
        if len(sanitized) <= limit:
            return sanitized
        marker = "...<truncated>"
        return f"{sanitized[: limit - len(marker)]}{marker}"

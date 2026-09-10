from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest
from app.media.process import (
    ProcessCancelledError,
    ProcessExecutionError,
    ProcessInactivityError,
    ProcessRunner,
    ProcessTimeoutError,
    _BoundedTextBuffer,
)


def test_runner_preserves_unicode_arguments_with_spaces(tmp_path: Path) -> None:
    script = tmp_path / "回声 程序.py"
    script.write_text("import sys\nprint(sys.argv[1])\n", encoding="utf-8")

    result = ProcessRunner().run(
        [sys.executable, str(script), "参数 含空格"],
        stage="测试参数",
    )

    assert result.stdout.strip() == "参数 含空格"
    assert result.exit_code == 0


def test_runner_rejects_shell_command_strings() -> None:
    with pytest.raises(TypeError, match="argument array"):
        ProcessRunner().run("program --unsafe", stage="测试参数")  # type: ignore[arg-type]


def test_runner_does_not_inherit_desktop_watchdog_stdin(tmp_path: Path) -> None:
    backend_root = Path(__file__).resolve().parents[2]
    script = tmp_path / "desktop_parent.py"
    script.write_text(
        "import os,sys,threading\n"
        f"sys.path.insert(0, {str(backend_root)!r})\n"
        "from app.media.process import ProcessRunner\n"
        "threading.Thread(target=lambda: sys.stdin.buffer.read(1), daemon=True).start()\n"
        "try:\n"
        "    result = ProcessRunner(terminate_timeout=0.2).run(\n"
        "        [sys.executable, '-c', 'import sys; print(repr(sys.stdin.read(1)))'],\n"
        "        stage='stdin isolation', timeout_seconds=2)\n"
        "    print(result.stdout.strip(), flush=True)\n"
        "except Exception as error:\n"
        "    print(type(error).__name__, flush=True)\n"
        "os._exit(0)\n",
        encoding="utf-8",
    )
    parent = subprocess.Popen(
        [sys.executable, str(script)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        # Keep the desktop parent's stdin open while its child starts.
        # communicate() would close it and accidentally conceal the regression.
        parent.wait(timeout=10)
        stdout, stderr = parent.communicate()
        assert parent.returncode == 0, stderr
        assert stdout.strip() == "''", (stdout, stderr)
    finally:
        if parent.poll() is None:
            parent.kill()
        parent.communicate()


def test_runner_reports_stage_exit_code_and_redacted_bounded_stderr() -> None:
    secret = "sk-private-value"
    noisy_error = f"first {secret} " + ("x" * 500) + " tail"

    with pytest.raises(ProcessExecutionError) as captured:
        ProcessRunner(stderr_limit=100).run(
            [sys.executable, "-c", f"import sys; sys.stderr.write({noisy_error!r}); sys.exit(7)"],
            stage="下载媒体",
            sensitive_values=[secret],
        )

    message = str(captured.value)
    assert "下载媒体" in message
    assert "exit code 7" in message
    assert secret not in message
    assert "<redacted>" in message
    assert len(captured.value.stderr) <= 100
    assert captured.value.exit_code == 7


def test_runner_redacts_cookie_and_bearer_values() -> None:
    error = "Cookie: session=private-cookie Authorization: Bearer private-bearer"

    with pytest.raises(ProcessExecutionError) as captured:
        ProcessRunner().run(
            [sys.executable, "-c", f"import sys; sys.stderr.write({error!r}); sys.exit(2)"],
            stage="redaction",
        )

    message = str(captured.value)
    assert "private-cookie" not in message
    assert "private-bearer" not in message


def test_runner_maps_spawn_failure_to_structured_stage_error(tmp_path: Path) -> None:
    missing = tmp_path / "missing-program.exe"

    with pytest.raises(ProcessExecutionError) as captured:
        ProcessRunner().run([str(missing)], stage="start missing tool")

    assert captured.value.stage == "start missing tool"
    assert captured.value.exit_code == -1


def test_runner_terminates_process_when_cancellation_is_requested() -> None:
    checks = 0

    def cancellation_requested() -> bool:
        nonlocal checks
        checks += 1
        return checks >= 3

    with pytest.raises(ProcessCancelledError, match="提取音频"):
        ProcessRunner(poll_interval=0.01, terminate_timeout=0.2).run(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            stage="提取音频",
            cancel_requested=cancellation_requested,
        )

    assert checks >= 3


def test_runner_terminates_hanging_process_at_wall_timeout() -> None:
    started = time.monotonic()

    with pytest.raises(ProcessTimeoutError, match="获取视频信息.*0.1"):
        ProcessRunner(poll_interval=0.01, terminate_timeout=0.2).run(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            stage="获取视频信息",
            timeout_seconds=0.1,
        )

    assert time.monotonic() - started < 2.0


def test_runner_terminates_process_after_output_inactivity() -> None:
    with pytest.raises(ProcessInactivityError, match="下载视频.*0.1"):
        ProcessRunner(poll_interval=0.01, terminate_timeout=0.2).run(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            stage="下载视频",
            inactivity_timeout_seconds=0.1,
        )


def test_runner_keeps_active_process_beyond_inactivity_duration() -> None:
    code = (
        "import sys,time; "
        "[(print(i, flush=True), time.sleep(0.05)) for i in range(6)]"
    )

    result = ProcessRunner(poll_interval=0.01).run(
        [sys.executable, "-c", code],
        stage="活跃下载",
        inactivity_timeout_seconds=0.12,
    )

    assert result.exit_code == 0
    assert "5" in result.stdout


def test_drain_requests_only_fixed_size_chunks_before_bounding_output() -> None:
    class ControlledStream:
        def __init__(self) -> None:
            self.remaining = "x" * 10_000
            self.read_sizes: list[int] = []
            self.closed = False

        def readline(self) -> str:
            raise AssertionError("unbounded readline must not be used")

        def read(self, size: int = -1) -> str:
            assert size == 4096
            self.read_sizes.append(size)
            chunk, self.remaining = self.remaining[:size], self.remaining[size:]
            return chunk

        def close(self) -> None:
            self.closed = True

    stream = ControlledStream()
    buffer = _BoundedTextBuffer(100)

    ProcessRunner._drain(stream, buffer)  # type: ignore[arg-type]

    assert stream.read_sizes == [4096, 4096, 4096, 4096]
    assert stream.closed is True
    assert len(buffer.value()) <= 100
    assert "<truncated>" in buffer.value()


def test_runner_treats_newline_free_periodic_output_as_activity() -> None:
    code = (
        "import sys,time; "
        "[(sys.stdout.write('x'), sys.stdout.flush(), time.sleep(0.05)) "
        "for _ in range(6)]"
    )

    result = ProcessRunner(poll_interval=0.01).run(
        [sys.executable, "-c", code],
        stage="无换行活跃下载",
        inactivity_timeout_seconds=0.12,
    )

    assert result.stdout == "xxxxxx"


def test_runner_bounds_stdout_and_stderr_while_process_is_running() -> None:
    result = ProcessRunner(stdout_limit=120, stderr_limit=100).run(
        [
            sys.executable,
            "-c",
            "import sys; sys.stdout.write('o' * 2000000); sys.stderr.write('e' * 2000000)",
        ],
        stage="bounded output",
    )

    assert len(result.stdout) <= 120
    assert len(result.stderr) <= 100
    assert "<truncated>" in result.stdout
    assert "<truncated>" in result.stderr


def test_runner_cancellation_stops_spawned_child_process(tmp_path: Path) -> None:
    child_marker = tmp_path / "orphan-child.txt"
    child_code = (
        "import pathlib,time; time.sleep(1); "
        f"pathlib.Path({str(child_marker)!r}).write_text('alive')"
    )
    parent_code = (
        "import subprocess,sys,time; "
        f"subprocess.Popen([sys.executable, '-c', {child_code!r}]); time.sleep(30)"
    )
    checks = 0

    def cancellation_requested() -> bool:
        nonlocal checks
        checks += 1
        return checks >= 5

    with pytest.raises(ProcessCancelledError):
        ProcessRunner(poll_interval=0.02, terminate_timeout=0.5).run(
            [sys.executable, "-c", parent_code],
            stage="cancel process tree",
            cancel_requested=cancellation_requested,
        )

    time.sleep(1.2)
    assert not child_marker.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process-group behavior")
def test_runner_starts_windows_process_in_its_own_group(monkeypatch: pytest.MonkeyPatch) -> None:
    original = subprocess.Popen
    captured: dict[str, object] = {}

    def recording_popen(*args: object, **kwargs: object) -> subprocess.Popen[str]:
        captured.update(kwargs)
        return original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(subprocess, "Popen", recording_popen)
    ProcessRunner().run([sys.executable, "-c", "pass"], stage="process group")

    assert int(captured["creationflags"]) & subprocess.CREATE_NEW_PROCESS_GROUP

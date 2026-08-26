from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from app.core.paths import ensure_inside_runtime
from app.db.types import Platform

_SAFE_VIDEO_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_SAFE_EXTENSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


@dataclass(frozen=True, slots=True)
class CachedArtifact:
    path: Path
    size_bytes: int
    checksum: str


class CacheLockCancelledError(RuntimeError):
    pass


class MediaCache:
    def __init__(self, runtime_root: Path) -> None:
        self.runtime_root = runtime_root.resolve()

    def video_path(self, platform: Platform, video_id: str, extension: str) -> Path:
        self._validate_video_id(video_id)
        self._validate_extension(extension)
        candidate = (
            self.runtime_root / "media" / "video" / platform.value / f"{video_id}.{extension}"
        )
        return ensure_inside_runtime(self.runtime_root, candidate, "video cache path")

    def audio_path(self, platform: Platform, video_id: str) -> Path:
        self._validate_video_id(video_id)
        candidate = self.runtime_root / "media" / "audio" / platform.value / f"{video_id}.wav"
        return ensure_inside_runtime(self.runtime_root, candidate, "audio cache path")

    def mark_complete(
        self, path: Path, *, metadata: Mapping[str, str] | None = None
    ) -> CachedArtifact:
        safe_path = self._managed_path(path)
        if safe_path.suffix == ".part":
            raise ValueError("partial media cannot be marked complete")
        if not safe_path.is_file():
            raise ValueError(f"media file does not exist: {safe_path}")

        artifact = self.fingerprint(safe_path)
        marker_path = self._marker_path(safe_path)
        marker_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_marker = marker_path.with_name(
            f"{marker_path.name}.{uuid.uuid4().hex}.tmp"
        )
        temporary_marker.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "size_bytes": artifact.size_bytes,
                    "checksum": artifact.checksum,
                    "metadata": dict(metadata or {}),
                },
                ensure_ascii=True,
            ),
            encoding="utf-8",
        )
        temporary_marker.replace(marker_path)
        return artifact

    def is_complete(
        self, path: Path, *, required_metadata: Mapping[str, str] | None = None
    ) -> bool:
        safe_path = self._managed_path(path)
        if safe_path.suffix == ".part" or not safe_path.is_file():
            return False

        marker_path = self._marker_path(safe_path)
        try:
            stored = json.loads(marker_path.read_text(encoding="utf-8"))
            current = self.fingerprint(safe_path)
            stored_metadata = stored.get("metadata", {})
            return (
                stored.get("schema_version") == 1
                and stored["size_bytes"] == current.size_bytes
                and stored["checksum"] == current.checksum
                and isinstance(stored_metadata, dict)
                and all(
                    stored_metadata.get(key) == value
                    for key, value in (required_metadata or {}).items()
                )
            )
        except (
            AttributeError,
            FileNotFoundError,
            KeyError,
            json.JSONDecodeError,
            OSError,
            TypeError,
        ):
            return False

    def fingerprint(self, path: Path) -> CachedArtifact:
        safe_path = self._managed_path(path)
        if not safe_path.is_file():
            raise ValueError(f"media file does not exist: {safe_path}")
        return self._inspect(safe_path)

    @contextmanager
    def artifact_lock(
        self,
        path: Path,
        *,
        cancel_requested: Callable[[], bool] | None = None,
        poll_interval: float = 0.05,
    ) -> Iterator[None]:
        safe_path = self._managed_path(path)
        lock_path = safe_path.with_name(f"{safe_path.name}.lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        token = f"{os.getpid()}:{uuid.uuid4().hex}"
        cancellation_check = cancel_requested or (lambda: False)

        while True:
            if cancellation_check():
                raise CacheLockCancelledError("media cache wait was cancelled")
            try:
                descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if self._lock_is_stale(lock_path):
                    try:
                        lock_path.unlink()
                    except FileNotFoundError:
                        pass
                    continue
                time.sleep(poll_interval)
                continue
            with os.fdopen(descriptor, "w", encoding="utf-8") as lock_file:
                lock_file.write(token)
            break

        try:
            yield
        finally:
            try:
                if lock_path.read_text(encoding="utf-8") == token:
                    lock_path.unlink()
            except FileNotFoundError:
                pass

    def _managed_path(self, path: Path) -> Path:
        return ensure_inside_runtime(self.runtime_root, path, "media cache file")

    @staticmethod
    def _validate_video_id(video_id: str) -> None:
        if not _SAFE_VIDEO_ID.fullmatch(video_id):
            raise ValueError(f"unsafe video ID: {video_id!r}")

    @staticmethod
    def _validate_extension(extension: str) -> None:
        if not _SAFE_EXTENSION.fullmatch(extension):
            raise ValueError(f"unsafe media extension: {extension!r}")

    @staticmethod
    def _inspect(path: Path) -> CachedArtifact:
        digest = hashlib.sha256()
        with path.open("rb") as media_file:
            for chunk in iter(lambda: media_file.read(1024 * 1024), b""):
                digest.update(chunk)
        return CachedArtifact(
            path=path,
            size_bytes=path.stat().st_size,
            checksum=digest.hexdigest(),
        )

    @staticmethod
    def _marker_path(path: Path) -> Path:
        return path.with_name(f"{path.name}.complete.json")

    @staticmethod
    def _lock_is_stale(lock_path: Path) -> bool:
        try:
            owner = lock_path.read_text(encoding="utf-8").split(":", 1)[0]
            owner_pid = int(owner)
        except (OSError, ValueError):
            try:
                return time.time() - lock_path.stat().st_mtime > 60
            except FileNotFoundError:
                return False
        if owner_pid == os.getpid():
            return False
        return not MediaCache._process_is_running(owner_pid)

    @staticmethod
    def _process_is_running(process_id: int) -> bool:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            synchronize = 0x00100000
            wait_timeout = 0x00000102
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            kernel32.WaitForSingleObject.restype = wintypes.DWORD
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = kernel32.OpenProcess(synchronize, False, process_id)
            if not handle:
                return ctypes.get_last_error() == 5
            try:
                return kernel32.WaitForSingleObject(handle, 0) == wait_timeout
            finally:
                kernel32.CloseHandle(handle)
        try:
            os.kill(process_id, 0)
        except OSError:
            return False
        return True

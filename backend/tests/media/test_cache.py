import os
import subprocess
import sys
from pathlib import Path

import pytest
from app.db.types import Platform
from app.media.cache import CacheLockCancelledError, MediaCache


def test_cache_builds_stable_video_and_audio_paths(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")

    assert cache.video_path(Platform.BILIBILI, "BV1xx411c7mD", "mp4") == (
        tmp_path
        / ".runtime"
        / "media"
        / "video"
        / "bilibili"
        / "BV1xx411c7mD.mp4"
    )
    assert cache.audio_path(Platform.DOUYIN, "7380000000000000000") == (
        tmp_path
        / ".runtime"
        / "media"
        / "audio"
        / "douyin"
        / "7380000000000000000.wav"
    )


@pytest.mark.parametrize("video_id", ["../escape", "a/b", "a\\b", "", ".hidden"])
def test_cache_rejects_unsafe_video_ids(tmp_path: Path, video_id: str) -> None:
    cache = MediaCache(tmp_path / ".runtime")

    with pytest.raises(ValueError, match="video ID"):
        cache.video_path(Platform.BILIBILI, video_id, "mp4")


def test_only_checksum_verified_file_is_reusable(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")
    path = cache.video_path(Platform.BILIBILI, "BV1xx411c7mD", "mp4")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"complete media")

    assert cache.is_complete(path) is False
    artifact = cache.mark_complete(path)
    assert artifact.path == path
    assert artifact.size_bytes == len(b"complete media")
    assert cache.is_complete(path) is True

    path.write_bytes(b"changed")
    assert cache.is_complete(path) is False


def test_part_file_is_never_treated_as_complete(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")
    part = cache.video_path(Platform.DOUYIN, "7380000000000000000", "mp4.part")
    part.parent.mkdir(parents=True)
    part.write_bytes(b"partial")

    with pytest.raises(ValueError, match="partial"):
        cache.mark_complete(part)


def test_completion_metadata_must_match_required_artifact_profile(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")
    path = cache.audio_path(Platform.BILIBILI, "BV1xx411c7mD")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"audio")

    cache.mark_complete(path, metadata={"profile": "pcm-16k-mono", "source": "abc"})

    assert cache.is_complete(
        path, required_metadata={"profile": "pcm-16k-mono", "source": "abc"}
    )
    assert not cache.is_complete(
        path, required_metadata={"profile": "pcm-16k-mono", "source": "changed"}
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process liveness semantics")
def test_live_foreign_cache_lock_is_not_reclaimed_or_terminated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = MediaCache(tmp_path / ".runtime")
    target = cache.video_path(Platform.BILIBILI, "BV1xx411c7mD", "mp4")
    target.parent.mkdir(parents=True)
    owner = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    lock_path = target.with_name(f"{target.name}.lock")
    lock_path.write_text(f"{owner.pid}:foreign", encoding="utf-8")
    monkeypatch.setattr(
        os,
        "kill",
        lambda *_args: (_ for _ in ()).throw(AssertionError("os.kill is unsafe here")),
    )
    checks = 0

    def cancellation_requested() -> bool:
        nonlocal checks
        checks += 1
        return checks > 3

    try:
        with (
            pytest.raises(CacheLockCancelledError),
            cache.artifact_lock(target, cancel_requested=cancellation_requested),
        ):
            pass
        assert owner.poll() is None
    finally:
        if owner.poll() is None:
            owner.terminate()
        owner.wait(timeout=2)
        lock_path.unlink(missing_ok=True)

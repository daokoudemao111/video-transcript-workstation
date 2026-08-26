from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from app.asr.errors import (
    ASRCancelledError,
    ASRInputError,
    ASRResultError,
    LocalASRError,
    RemoteASRError,
    UploadApprovalRequiredError,
)
from app.asr.service import ASRService
from app.asr.types import ASRRequest, ASRResult, ASRSegmentData
from app.db.types import EngineMode


def make_request(tmp_path: Path) -> ASRRequest:
    audio = tmp_path / ".runtime" / "media" / "audio" / "complete.wav"
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"complete audio")
    return ASRRequest(task_id=8, video_id=3, audio_path=audio, language_hint="zh")


def make_result(text: str, mode: EngineMode = EngineMode.LOCAL) -> ASRResult:
    return ASRResult(
        segments=(ASRSegmentData(0, 800, text, 0.9),),
        full_text=text,
        language="zh",
        model_name="test-model",
        mode=mode,
        model_info={},
    )


class RecordingEngine:
    def __init__(
        self,
        *,
        result: ASRResult | None = None,
        error: Exception | None = None,
        mode: EngineMode = EngineMode.LOCAL,
    ) -> None:
        self.mode = mode
        self.result = result
        self.error = error
        self.calls: list[tuple[ASRRequest, str | None]] = []

    def transcribe(
        self,
        request: ASRRequest,
        *,
        cancel_requested: Callable[[], bool] | None = None,
        upload_approval_id: str | None = None,
    ) -> ASRResult:
        self.calls.append((request, upload_approval_id))
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


class RecordingRepository:
    def __init__(self) -> None:
        self.saved: list[tuple[int, ASRResult]] = []

    def replace_result(self, video_id: int, result: ASRResult) -> object:
        self.saved.append((video_id, result))
        return object()


def test_service_calls_primary_with_complete_request_and_persists(tmp_path: Path) -> None:
    request = make_request(tmp_path)
    result = make_result("完整音频")
    primary = RecordingEngine(result=result)
    repository = RecordingRepository()

    returned = ASRService(primary, repository).run(request)

    assert returned is result
    assert primary.calls == [(request, None)]
    assert repository.saved == [(request.video_id, result)]


def test_local_failure_does_not_fallback_by_default(tmp_path: Path) -> None:
    request = make_request(tmp_path)
    primary = RecordingEngine(error=LocalASRError("local unavailable"))
    fallback = RecordingEngine(result=make_result("remote", EngineMode.OPENAI_COMPATIBLE))
    repository = RecordingRepository()

    with pytest.raises(LocalASRError, match="local unavailable"):
        ASRService(primary, repository, fallback=fallback).run(request)

    assert fallback.calls == []
    assert repository.saved == []


def test_enabled_fallback_still_requires_upload_approval(tmp_path: Path) -> None:
    request = make_request(tmp_path)
    primary = RecordingEngine(error=LocalASRError("local failed"))
    fallback = RecordingEngine(error=UploadApprovalRequiredError("approval required"))
    repository = RecordingRepository()

    with pytest.raises(UploadApprovalRequiredError, match="approval required"):
        ASRService(
            primary,
            repository,
            fallback=fallback,
            allow_api_fallback=True,
        ).run(request)

    assert fallback.calls == [(request, None)]
    assert repository.saved == []


def test_approved_fallback_is_forwarded_and_persisted(tmp_path: Path) -> None:
    request = make_request(tmp_path)
    primary = RecordingEngine(error=LocalASRError("local failed"))
    remote_result = make_result("服务器识别", EngineMode.OPENAI_COMPATIBLE)
    fallback = RecordingEngine(result=remote_result, mode=EngineMode.OPENAI_COMPATIBLE)
    repository = RecordingRepository()

    returned = ASRService(
        primary,
        repository,
        fallback=fallback,
        allow_api_fallback=True,
    ).run(request, upload_approval_id="one-time-approval")

    assert returned is remote_result
    assert fallback.calls == [(request, "one-time-approval")]
    assert repository.saved == [(request.video_id, remote_result)]


def test_cancellation_before_primary_skips_engine_and_persistence(tmp_path: Path) -> None:
    request = make_request(tmp_path)
    primary = RecordingEngine(result=make_result("不应调用"))
    repository = RecordingRepository()

    with pytest.raises(ASRCancelledError):
        ASRService(primary, repository).run(request, cancel_requested=lambda: True)

    assert primary.calls == []
    assert repository.saved == []


def test_cancellation_after_inference_skips_persistence(tmp_path: Path) -> None:
    request = make_request(tmp_path)
    primary = RecordingEngine(result=make_result("已识别但不保存"))
    repository = RecordingRepository()
    checkpoints = iter([False, True])

    with pytest.raises(ASRCancelledError):
        ASRService(primary, repository).run(
            request,
            cancel_requested=lambda: next(checkpoints),
        )

    assert len(primary.calls) == 1
    assert repository.saved == []


@pytest.mark.parametrize(
    "error",
    [ASRInputError("bad audio"), RemoteASRError("remote failed")],
)
def test_non_local_failures_never_trigger_fallback_or_persistence(
    tmp_path: Path, error: Exception
) -> None:
    request = make_request(tmp_path)
    primary = RecordingEngine(error=error)
    fallback = RecordingEngine(result=make_result("不应回退"))
    repository = RecordingRepository()

    with pytest.raises(type(error), match=str(error)):
        ASRService(
            primary,
            repository,
            fallback=fallback,
            allow_api_fallback=True,
        ).run(request, upload_approval_id="approval")

    assert fallback.calls == []
    assert repository.saved == []


def test_service_rejects_invalid_engine_result_before_persistence(tmp_path: Path) -> None:
    request = make_request(tmp_path)
    invalid = ASRResult(
        segments=(ASRSegmentData(0, 800, "分段", 0.9),),
        full_text="不一致全文",
        language="zh",
        model_name="test",
        mode=EngineMode.LOCAL,
        model_info={},
    )
    repository = RecordingRepository()

    with pytest.raises(ASRResultError, match="full text"):
        ASRService(RecordingEngine(result=invalid), repository).run(request)

    assert repository.saved == []

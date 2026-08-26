from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest
from app.asr.approval import UploadApprovalGate
from app.asr.errors import (
    ASRCancelledError,
    RemoteASRError,
    UploadApprovalRequiredError,
)
from app.asr.remote import OpenAICompatibleASREngine
from app.asr.types import ASRRequest, OpenAIASRConfig
from app.db.types import EngineMode
from pydantic import SecretStr


def make_request(tmp_path: Path) -> tuple[Path, ASRRequest, bytes]:
    runtime = tmp_path / ".runtime"
    audio = runtime / "media" / "audio" / "bilibili" / "BV1.wav"
    audio.parent.mkdir(parents=True)
    content = b"complete wav payload"
    audio.write_bytes(content)
    return runtime, ASRRequest(8, 3, audio, "zh"), content


def make_config(secret: str = "sk-private-asr") -> OpenAIASRConfig:
    return OpenAIASRConfig(
        base_url="https://asr.example.test/v1/",
        model_name="whisper-1",
        api_key=SecretStr(secret),
        timeout_seconds=10,
        max_retries=2,
    )


def approve(
    gate: UploadApprovalGate,
    request: ASRRequest,
    content: bytes,
    config: OpenAIASRConfig,
) -> str:
    return gate.issue(
        task_id=request.task_id,
        audio_checksum=hashlib.sha256(content).hexdigest(),
        base_url=config.base_url,
        model_name=config.model_name,
        approved=True,
    )


def success_response(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "language": "zh",
            "segments": [
                {"start": 0.0, "end": 0.8, "text": "第一句", "confidence": 0.9},
                {"start": 0.9, "end": 1.4, "text": "第二句", "confidence": 0.8},
            ],
        },
        request=request,
    )


def test_remote_engine_sends_no_request_without_approval(tmp_path: Path) -> None:
    runtime, request, _ = make_request(tmp_path)
    requests: list[httpx.Request] = []

    def transport(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return success_response(request)

    engine = OpenAICompatibleASREngine(
        runtime, make_config(), UploadApprovalGate(), httpx.Client(transport=httpx.MockTransport(transport))
    )

    with pytest.raises(UploadApprovalRequiredError, match="approval"):
        engine.transcribe(request)
    assert requests == []


def test_remote_engine_posts_complete_multipart_and_maps_segments(tmp_path: Path) -> None:
    runtime, request, content = make_request(tmp_path)
    config = make_config()
    gate = UploadApprovalGate()
    approval_id = approve(gate, request, content, config)
    requests: list[httpx.Request] = []

    def transport(http_request: httpx.Request) -> httpx.Response:
        requests.append(http_request)
        body = http_request.content
        assert http_request.url == "https://asr.example.test/v1/audio/transcriptions"
        assert http_request.headers["authorization"] == "Bearer sk-private-asr"
        assert b'name="model"' in body and b"whisper-1" in body
        assert b'name="response_format"' in body and b"verbose_json" in body
        assert b'filename="BV1.wav"' in body
        assert content in body
        return success_response(http_request)

    engine = OpenAICompatibleASREngine(
        runtime, config, gate, httpx.Client(transport=httpx.MockTransport(transport))
    )
    result = engine.transcribe(request, upload_approval_id=approval_id)

    assert len(requests) == 1
    assert result.mode is EngineMode.OPENAI_COMPATIBLE
    assert result.full_text == "第一句\n第二句"
    assert [(item.start_ms, item.end_ms) for item in result.segments] == [(0, 800), (900, 1400)]


def test_remote_engine_uploads_approved_snapshot_if_source_changes(tmp_path: Path) -> None:
    runtime, request, approved_content = make_request(tmp_path)
    config = make_config()

    class MutatingGate(UploadApprovalGate):
        def consume(self, approval_id: str, **values: object) -> None:
            super().consume(approval_id, **values)  # type: ignore[arg-type]
            request.audio_path.write_bytes(b"replacement after approval")

    gate = MutatingGate()
    approval_id = approve(gate, request, approved_content, config)

    def transport(http_request: httpx.Request) -> httpx.Response:
        assert approved_content in http_request.content
        assert b"replacement after approval" not in http_request.content
        return success_response(http_request)

    OpenAICompatibleASREngine(
        runtime, config, gate, httpx.Client(transport=httpx.MockTransport(transport))
    ).transcribe(request, upload_approval_id=approval_id)


def test_remote_engine_retries_transient_server_failure_with_one_approval(tmp_path: Path) -> None:
    runtime, request, content = make_request(tmp_path)
    config = make_config()
    gate = UploadApprovalGate()
    approval_id = approve(gate, request, content, config)
    attempts = 0

    def transport(http_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(503, text="busy", request=http_request)
        return success_response(http_request)

    result = OpenAICompatibleASREngine(
        runtime, config, gate, httpx.Client(transport=httpx.MockTransport(transport))
    ).transcribe(request, upload_approval_id=approval_id)

    assert attempts == 2
    assert result.full_text.startswith("第一句")


def test_remote_engine_rejects_bad_result_and_redacts_server_secret(tmp_path: Path) -> None:
    runtime, request, content = make_request(tmp_path)
    secret = "sk-private-asr"
    config = make_config(secret)
    gate = UploadApprovalGate()
    approval_id = approve(gate, request, content, config)

    def transport(http_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            text=f"api_key={secret} Authorization: Bearer {secret}",
            request=http_request,
        )

    with pytest.raises(RemoteASRError) as captured:
        OpenAICompatibleASREngine(
            runtime, config, gate, httpx.Client(transport=httpx.MockTransport(transport))
        ).transcribe(request, upload_approval_id=approval_id)
    assert secret not in str(captured.value)
    assert captured.value.__cause__ is None
    assert "400" in str(captured.value)

    second_gate = UploadApprovalGate()
    second_id = approve(second_gate, request, content, config)
    malformed = httpx.MockTransport(
        lambda http_request: httpx.Response(
            200, content=json.dumps({"segments": []}).encode(), request=http_request
        )
    )
    with pytest.raises(RemoteASRError, match="invalid"):
        OpenAICompatibleASREngine(runtime, config, second_gate, httpx.Client(transport=malformed)).transcribe(
            request, upload_approval_id=second_id
        )


def test_remote_engine_cancels_before_consuming_approval_or_request(tmp_path: Path) -> None:
    runtime, request, content = make_request(tmp_path)
    config = make_config()
    gate = UploadApprovalGate()
    approval_id = approve(gate, request, content, config)
    requests: list[httpx.Request] = []
    transport = httpx.MockTransport(
        lambda http_request: requests.append(http_request) or success_response(http_request)
    )

    with pytest.raises(ASRCancelledError):
        OpenAICompatibleASREngine(
            runtime, config, gate, httpx.Client(transport=transport)
        ).transcribe(
            request,
            upload_approval_id=approval_id,
            cancel_requested=lambda: True,
        )
    assert requests == []

    # Cancellation occurred before consumption, so the same explicit approval remains valid.
    gate.consume(
        approval_id,
        task_id=request.task_id,
        audio_checksum=hashlib.sha256(content).hexdigest(),
        base_url=config.base_url,
        model_name=config.model_name,
        upload_type="audio",
    )


@pytest.mark.parametrize(
    "segment",
    [
        {"start": 0, "end": 1, "text": None},
        {"start": True, "end": 1, "text": "bad"},
        {"start": 0, "end": float("inf"), "text": "bad"},
        {"start": 0, "end": 1, "text": "bad", "confidence": float("nan")},
    ],
)
def test_remote_engine_rejects_malformed_segment_types(
    tmp_path: Path, segment: dict[str, object]
) -> None:
    runtime, request, content = make_request(tmp_path)
    config = make_config()
    gate = UploadApprovalGate()
    approval_id = approve(gate, request, content, config)
    transport = httpx.MockTransport(
        lambda http_request: httpx.Response(
            200,
            content=(
                '{"segments": [' + json.dumps(segment, allow_nan=True) + "]}"
            ).encode(),
            request=http_request,
        )
    )

    with pytest.raises(RemoteASRError, match="invalid"):
        OpenAICompatibleASREngine(
            runtime, config, gate, httpx.Client(transport=transport)
        ).transcribe(request, upload_approval_id=approval_id)

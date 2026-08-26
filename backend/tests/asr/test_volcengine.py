from __future__ import annotations

import base64
import hashlib
from pathlib import Path

import httpx
import pytest
from app.asr.approval import UploadApprovalGate
from app.asr.errors import ASRCancelledError, RemoteASRError, UploadApprovalRequiredError
from app.asr.types import ASRRequest
from app.asr.volcengine import VolcengineASRConfig, VolcengineASREngine
from pydantic import SecretStr

SUBMIT_ENDPOINT = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/submit"
QUERY_ENDPOINT = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/query"


def make_request(tmp_path: Path) -> tuple[Path, ASRRequest, bytes]:
    runtime = tmp_path / ".runtime"
    audio = runtime / "media" / "audio" / "bilibili" / "BV1.wav"
    audio.parent.mkdir(parents=True)
    content = b"complete wav payload"
    audio.write_bytes(content)
    return runtime, ASRRequest(8, 3, audio, "zh"), content


def make_config(token: str = "private-access-token", retries: int = 2) -> VolcengineASRConfig:
    return VolcengineASRConfig(
        app_id="5722013751",
        access_token=SecretStr(token),
        timeout_seconds=10,
        max_retries=retries,
    )


def approve(
    gate: UploadApprovalGate,
    request: ASRRequest,
    content: bytes,
    config: VolcengineASRConfig,
) -> str:
    return gate.issue(
        task_id=request.task_id,
        audio_checksum=hashlib.sha256(content).hexdigest(),
        base_url=config.submit_endpoint,
        model_name=config.resource_id,
        approved=True,
    )


def submit_response(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        headers={"X-Api-Status-Code": "20000000"},
        request=request,
    )


def success_response(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        headers={"X-Api-Status-Code": "20000000"},
        json={
            "result": {
                "text": "测试连接",
                "utterances": [
                    {"start_time": 120, "end_time": 860, "text": "测试连接"},
                    {"start_time": 900, "end_time": 1300, "text": "成功"},
                ],
            }
        },
        request=request,
    )


def test_volcengine_sends_no_request_without_upload_approval(tmp_path: Path) -> None:
    runtime, request, _ = make_request(tmp_path)
    requests: list[httpx.Request] = []
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda value: requests.append(value) or success_response(value)
        )
    )
    engine = VolcengineASREngine(runtime, make_config(), UploadApprovalGate(), client)

    with pytest.raises(UploadApprovalRequiredError):
        engine.transcribe(request)

    assert requests == []


def test_volcengine_posts_base64_audio_and_maps_utterances(tmp_path: Path) -> None:
    runtime, request, content = make_request(tmp_path)
    config = make_config()
    gate = UploadApprovalGate()
    seen: list[httpx.Request] = []

    def transport(value: httpx.Request) -> httpx.Response:
        seen.append(value)
        if str(value.url) == SUBMIT_ENDPOINT:
            return submit_response(value)
        return success_response(value)

    engine = VolcengineASREngine(
        runtime,
        config,
        gate,
        httpx.Client(transport=httpx.MockTransport(transport)),
    )
    result = engine.transcribe(request, upload_approval_id=approve(gate, request, content, config))

    assert len(seen) == 2
    submitted, queried = seen
    assert str(submitted.url) == SUBMIT_ENDPOINT
    assert submitted.headers["X-Api-App-Key"] == "5722013751"
    assert submitted.headers["X-Api-Access-Key"] == "private-access-token"
    assert submitted.headers["X-Api-Resource-Id"] == "volc.seedasr.auc"
    assert submitted.headers["X-Api-Sequence"] == "-1"
    assert submitted.headers["X-Api-Request-Id"]
    payload = __import__("json").loads(submitted.content)
    assert base64.b64decode(payload["audio"]["data"]) == content
    assert payload["request"] == {
        "model_name": "bigmodel",
        "enable_itn": True,
        "enable_punc": True,
        "enable_ddc": True,
        "show_utterances": True,
    }
    assert str(queried.url) == QUERY_ENDPOINT
    assert queried.headers["X-Api-Request-Id"] == submitted.headers["X-Api-Request-Id"]
    assert "X-Api-Sequence" not in queried.headers
    assert __import__("json").loads(queried.content) == {}
    assert [(item.start_ms, item.end_ms, item.text) for item in result.segments] == [
        (120, 860, "测试连接"),
        (900, 1300, "成功"),
    ]
    assert result.full_text == "测试连接\n成功"
    assert result.model_info["provider"] == "volcengine"


def test_volcengine_retries_transient_server_error(tmp_path: Path) -> None:
    runtime, request, content = make_request(tmp_path)
    config = make_config(retries=1)
    gate = UploadApprovalGate()
    submit_attempts = 0

    def transport(value: httpx.Request) -> httpx.Response:
        nonlocal submit_attempts
        if str(value.url) == QUERY_ENDPOINT:
            return success_response(value)
        submit_attempts += 1
        if submit_attempts == 1:
            return httpx.Response(503, request=value)
        return submit_response(value)

    engine = VolcengineASREngine(
        runtime,
        config,
        gate,
        httpx.Client(transport=httpx.MockTransport(transport)),
    )
    engine.transcribe(request, upload_approval_id=approve(gate, request, content, config))

    assert submit_attempts == 2


def test_volcengine_polls_until_standard_result_is_ready(tmp_path: Path) -> None:
    runtime, request, content = make_request(tmp_path)
    config = make_config()
    gate = UploadApprovalGate()
    query_attempts = 0

    def transport(value: httpx.Request) -> httpx.Response:
        nonlocal query_attempts
        if str(value.url) == SUBMIT_ENDPOINT:
            return submit_response(value)
        query_attempts += 1
        if query_attempts == 1:
            return httpx.Response(
                200,
                headers={"X-Api-Status-Code": "20000001"},
                json={},
                request=value,
            )
        return success_response(value)

    engine = VolcengineASREngine(
        runtime,
        config,
        gate,
        httpx.Client(transport=httpx.MockTransport(transport)),
    )
    result = engine.transcribe(
        request,
        upload_approval_id=approve(gate, request, content, config),
    )

    assert query_attempts == 2
    assert result.full_text == "测试连接\n成功"


@pytest.mark.parametrize(
    ("status", "message"),
    [
        ("20000003", "未检测到有效语音"),
        ("45000000", "鉴权、参数或资源配置"),
        ("45000030", "未开通.*volc.seedasr.auc"),
    ],
)
def test_volcengine_maps_provider_status_without_leaking_token(
    tmp_path: Path,
    status: str,
    message: str,
) -> None:
    runtime, request, content = make_request(tmp_path)
    config = make_config()
    gate = UploadApprovalGate()

    def transport(value: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"X-Api-Status-Code": status},
            json={},
            request=value,
        )

    engine = VolcengineASREngine(
        runtime,
        config,
        gate,
        httpx.Client(transport=httpx.MockTransport(transport)),
    )
    with pytest.raises(RemoteASRError, match=message) as caught:
        engine.transcribe(request, upload_approval_id=approve(gate, request, content, config))

    assert "private-access-token" not in str(caught.value)


def test_volcengine_honors_cancellation_before_request(tmp_path: Path) -> None:
    runtime, request, content = make_request(tmp_path)
    config = make_config()
    gate = UploadApprovalGate()
    engine = VolcengineASREngine(
        runtime,
        config,
        gate,
        httpx.Client(transport=httpx.MockTransport(success_response)),
    )

    with pytest.raises(ASRCancelledError):
        engine.transcribe(
            request,
            upload_approval_id=approve(gate, request, content, config),
            cancel_requested=lambda: True,
        )


def test_volcengine_accepts_full_text_without_timestamps(tmp_path: Path) -> None:
    runtime, request, content = make_request(tmp_path)
    config = make_config()
    gate = UploadApprovalGate()

    def malformed(value: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"X-Api-Status-Code": "20000000"},
            json={"result": {"text": "missing utterances"}},
            request=value,
        )

    engine = VolcengineASREngine(
        runtime,
        config,
        gate,
        httpx.Client(transport=httpx.MockTransport(malformed)),
    )
    result = engine.transcribe(
        request, upload_approval_id=approve(gate, request, content, config)
    )

    assert result.full_text == "missing utterances"
    assert result.segments == ()
    assert result.model_info["timestamps_available"] is False


def test_volcengine_rejects_result_without_text_or_utterances(tmp_path: Path) -> None:
    runtime, request, content = make_request(tmp_path)
    config = make_config()
    gate = UploadApprovalGate()

    def malformed(value: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"X-Api-Status-Code": "20000000"},
            json={"result": {}},
            request=value,
        )

    engine = VolcengineASREngine(
        runtime, config, gate, httpx.Client(transport=httpx.MockTransport(malformed))
    )
    with pytest.raises(RemoteASRError, match="无效"):
        engine.transcribe(
            request, upload_approval_id=approve(gate, request, content, config)
        )

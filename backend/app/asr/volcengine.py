from __future__ import annotations

import base64
import hashlib
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from pydantic import SecretStr

from app.asr.approval import UploadApprovalGate
from app.asr.errors import (
    ASRCancelledError,
    ASRConfigurationError,
    ASRResultError,
    RemoteASRError,
    UploadApprovalError,
    UploadApprovalRequiredError,
)
from app.asr.types import ASRRequest, ASRResult, ASRSegmentData
from app.asr.validation import build_result, validate_audio_path
from app.db.types import EngineMode


@dataclass(frozen=True, slots=True)
class VolcengineASRConfig:
    app_id: str
    access_token: SecretStr = field(repr=False)
    resource_id: str = "volc.seedasr.auc"
    submit_endpoint: str = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/submit"
    query_endpoint: str = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/query"
    timeout_seconds: float = 300.0
    max_retries: int = 2
    poll_interval_seconds: float = 0.5


class VolcengineASREngine:
    mode = EngineMode.OPENAI_COMPATIBLE
    max_audio_bytes = 512 * 1024 * 1024

    def __init__(
        self,
        runtime_root: Path,
        config: VolcengineASRConfig,
        approval_gate: UploadApprovalGate,
        client: httpx.Client,
    ) -> None:
        if (
            not config.app_id.strip()
            or not config.access_token.get_secret_value()
            or config.resource_id != "volc.seedasr.auc"
            or config.timeout_seconds <= 0
            or config.max_retries < 0
            or config.poll_interval_seconds < 0
        ):
            raise ASRConfigurationError("火山引擎语音识别配置无效")
        self.runtime_root = runtime_root.resolve()
        self.config = config
        self.approval_gate = approval_gate
        self.client = client

    def transcribe(
        self,
        request: ASRRequest,
        *,
        cancel_requested: Callable[[], bool] | None = None,
        upload_approval_id: str | None = None,
    ) -> ASRResult:
        audio_path = validate_audio_path(self.runtime_root, request.audio_path)
        cancellation_check = cancel_requested or (lambda: False)
        self._checkpoint(cancellation_check)
        if not upload_approval_id:
            raise UploadApprovalRequiredError("使用在线语音识别前必须同意上传完整音频")

        return self.transcribe_bytes(
            task_id=request.task_id,
            audio=audio_path.read_bytes(),
            upload_approval_id=upload_approval_id,
            cancel_requested=cancellation_check,
        )

    def transcribe_bytes(
        self,
        *,
        task_id: int,
        audio: bytes,
        upload_approval_id: str,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> ASRResult:
        cancellation_check = cancel_requested or (lambda: False)
        self._checkpoint(cancellation_check)
        if len(audio) > self.max_audio_bytes:
            size_mib = len(audio) / 1024 / 1024
            raise RemoteASRError(f"音频大小 {size_mib:.1f} MiB，超过火山引擎 512 MiB 限制")
        try:
            self.approval_gate.consume(
                upload_approval_id,
                task_id=task_id,
                audio_checksum=hashlib.sha256(audio).hexdigest(),
                base_url=self.config.submit_endpoint,
                model_name=self.config.resource_id,
                upload_type="audio",
            )
        except UploadApprovalError as error:
            raise UploadApprovalRequiredError(str(error)) from None

        request_id = self._submit(audio, cancellation_check)
        response = self._query(request_id, cancellation_check)
        self._checkpoint(cancellation_check)
        return self._parse_response(response)

    def _submit(
        self,
        audio: bytes,
        cancellation_check: Callable[[], bool],
    ) -> str:
        request_id = str(uuid.uuid4())
        payload = {
            "user": {"uid": self.config.app_id},
            "audio": {"data": base64.b64encode(audio).decode("ascii")},
            "request": {
                "model_name": "bigmodel",
                "enable_itn": True,
                "enable_punc": True,
                "enable_ddc": True,
                "show_utterances": True,
            },
        }
        headers = self._headers(request_id)
        headers["X-Api-Sequence"] = "-1"
        response = self._post(
            self.config.submit_endpoint,
            payload,
            headers,
            cancellation_check,
        )
        self._require_success(response)
        return request_id

    def _query(
        self,
        request_id: str,
        cancellation_check: Callable[[], bool],
    ) -> httpx.Response:
        deadline = time.monotonic() + self.config.timeout_seconds
        headers = self._headers(request_id)
        while True:
            self._checkpoint(cancellation_check)
            response = self._post(
                self.config.query_endpoint,
                {},
                headers,
                cancellation_check,
            )
            status = response.headers.get("X-Api-Status-Code", "")
            if status == "20000000" and response.is_success:
                return response
            if status != "20000001":
                self._raise_provider_error(response)
            if time.monotonic() >= deadline:
                raise RemoteASRError("等待火山引擎语音识别结果超时")
            if self.config.poll_interval_seconds:
                time.sleep(self.config.poll_interval_seconds)

    def _post(
        self,
        endpoint: str,
        payload: object,
        headers: Mapping[str, str],
        cancellation_check: Callable[[], bool],
    ) -> httpx.Response:
        for attempt in range(self.config.max_retries + 1):
            self._checkpoint(cancellation_check)
            try:
                response = self.client.post(
                    endpoint,
                    json=payload,
                    headers=headers,
                    timeout=self.config.timeout_seconds,
                )
            except httpx.HTTPError:
                if attempt < self.config.max_retries:
                    continue
                raise RemoteASRError("无法连接火山引擎语音识别服务") from None

            status = response.headers.get("X-Api-Status-Code", "")
            transient = response.status_code == 429 or response.status_code >= 500
            transient = transient or status.startswith("55")
            if transient and attempt < self.config.max_retries:
                continue
            return response
        raise RemoteASRError("火山引擎语音识别重试次数已用尽")

    def _headers(self, request_id: str) -> dict[str, str]:
        return {
            "X-Api-App-Key": self.config.app_id,
            "X-Api-Access-Key": self.config.access_token.get_secret_value(),
            "X-Api-Resource-Id": self.config.resource_id,
            "X-Api-Request-Id": request_id,
        }

    def _require_success(self, response: httpx.Response) -> None:
        status = response.headers.get("X-Api-Status-Code", "")
        if status == "20000000" and response.is_success:
            return
        self._raise_provider_error(response)

    def _raise_provider_error(self, response: httpx.Response) -> None:
        status = response.headers.get("X-Api-Status-Code", "")
        if status == "20000003":
            raise RemoteASRError("火山引擎未检测到有效语音")
        if status == "45000030":
            raise RemoteASRError("火山引擎未开通录音文件识别标准版资源 volc.seedasr.auc")
        if status.startswith("45"):
            raise RemoteASRError(
                "火山引擎鉴权、参数或资源配置错误，请检查 APP ID、Access Token 和服务开通状态"
            )
        if not response.is_success:
            raise RemoteASRError(f"火山引擎语音识别请求失败（HTTP {response.status_code}）")
        if status.startswith("55"):
            raise RemoteASRError("火山引擎服务暂时不可用，请稍后重试")
        raise RemoteASRError("火山引擎返回未知状态，请稍后重试")

    def _parse_response(self, response: httpx.Response) -> ASRResult:
        try:
            payload = response.json()
            if not isinstance(payload, Mapping):
                raise TypeError
            result = payload["result"]
            if not isinstance(result, Mapping):
                raise TypeError
            utterances = result.get("utterances")
            if utterances is None:
                segments: tuple[ASRSegmentData, ...] = ()
            elif isinstance(utterances, Sequence) and not isinstance(utterances, (str, bytes)):
                segments = tuple(self._map_segment(item) for item in utterances)
            else:
                raise TypeError
            text = result.get("text")
            if not segments and (not isinstance(text, str) or not text.strip()):
                raise ValueError
            timestamps_available = bool(segments)
            return build_result(
                segments=segments,
                full_text=None if timestamps_available else text,
                language="zh",
                model_name=self.config.resource_id,
                mode=self.mode,
                model_info={
                    "provider": "volcengine",
                    "resource_id": self.config.resource_id,
                    "submit_endpoint": self.config.submit_endpoint,
                    "query_endpoint": self.config.query_endpoint,
                    "timestamps_available": timestamps_available,
                },
            )
        except (KeyError, TypeError, ValueError, ASRResultError):
            raise RemoteASRError("火山引擎返回了无效的语音识别结果") from None

    @staticmethod
    def _map_segment(value: object) -> ASRSegmentData:
        if not isinstance(value, Mapping):
            raise TypeError
        start = value["start_time"]
        end = value["end_time"]
        text = value["text"]
        if (
            isinstance(start, bool)
            or not isinstance(start, int)
            or isinstance(end, bool)
            or not isinstance(end, int)
            or not isinstance(text, str)
        ):
            raise TypeError
        return ASRSegmentData(
            start_ms=start,
            end_ms=end,
            text=text,
            confidence=None,
        )

    @staticmethod
    def _checkpoint(cancellation_check: Callable[[], bool]) -> None:
        if cancellation_check():
            raise ASRCancelledError("火山引擎语音识别已取消")


def create_volcengine_engine(
    runtime_root: Path,
    app_id: str,
    access_token: SecretStr,
    resource_id: str,
    approval_gate: UploadApprovalGate,
    client: httpx.Client,
) -> VolcengineASREngine:
    return VolcengineASREngine(
        runtime_root,
        VolcengineASRConfig(
            app_id=app_id,
            access_token=access_token,
            resource_id=resource_id,
        ),
        approval_gate,
        client,
    )

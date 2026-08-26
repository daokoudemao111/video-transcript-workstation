from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Callable, Mapping, Sequence
from numbers import Real
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx

from app.asr.approval import UploadApprovalGate, normalize_base_url
from app.asr.errors import (
    ASRCancelledError,
    ASRConfigurationError,
    ASRResultError,
    RemoteASRError,
    UploadApprovalError,
    UploadApprovalRequiredError,
)
from app.asr.types import ASRRequest, ASRResult, ASRSegmentData, OpenAIASRConfig
from app.asr.validation import build_result, validate_audio_path
from app.db.types import EngineMode


class OpenAICompatibleASREngine:
    mode = EngineMode.OPENAI_COMPATIBLE

    def __init__(
        self,
        runtime_root: Path,
        config: OpenAIASRConfig,
        approval_gate: UploadApprovalGate,
        client: httpx.Client,
    ) -> None:
        if config.timeout_seconds <= 0 or config.max_retries < 0:
            raise ASRConfigurationError("Remote ASR timeout and retries are invalid")
        if not config.model_name.strip() or not config.api_key.get_secret_value():
            raise ASRConfigurationError("Remote ASR model and API key are required")
        self.runtime_root = runtime_root.resolve()
        self.config = config
        self.base_url = normalize_base_url(config.base_url)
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
            raise UploadApprovalRequiredError("Explicit audio upload approval is required")
        snapshot_path, checksum = self._snapshot(audio_path, cancellation_check)
        try:
            self.approval_gate.consume(
                upload_approval_id,
                task_id=request.task_id,
                audio_checksum=checksum,
                base_url=self.base_url,
                model_name=self.config.model_name,
                upload_type="audio",
            )
        except UploadApprovalError as error:
            snapshot_path.unlink(missing_ok=True)
            raise UploadApprovalRequiredError(str(error)) from None

        try:
            self._checkpoint(cancellation_check)
            response = self._request(
                snapshot_path, audio_path.name, request.language_hint, cancellation_check
            )
            self._checkpoint(cancellation_check)
            return self._parse_response(response)
        finally:
            snapshot_path.unlink(missing_ok=True)

    def _request(
        self,
        audio_path: Path,
        filename: str,
        language_hint: str | None,
        cancellation_check: Callable[[], bool],
    ) -> httpx.Response:
        endpoint = f"{self.base_url}/audio/transcriptions"
        secret = self.config.api_key.get_secret_value()
        data = {"model": self.config.model_name, "response_format": "verbose_json"}
        if language_hint:
            data["language"] = language_hint

        for attempt in range(self.config.max_retries + 1):
            self._checkpoint(cancellation_check)
            try:
                with audio_path.open("rb") as audio_file:
                    response = self.client.post(
                        endpoint,
                        data=data,
                        files={"file": (filename, audio_file, "audio/wav")},
                        headers={"Authorization": f"Bearer {secret}"},
                        timeout=self.config.timeout_seconds,
                    )
            except httpx.HTTPError:
                if attempt < self.config.max_retries:
                    continue
                raise RemoteASRError("Remote ASR request failed") from None
            if response.is_success:
                return response
            if (response.status_code == 429 or response.status_code >= 500) and attempt < (
                self.config.max_retries
            ):
                continue
            raise RemoteASRError(f"Remote ASR returned HTTP {response.status_code}")
        raise RemoteASRError("Remote ASR exhausted retries")

    def _parse_response(self, response: httpx.Response) -> ASRResult:
        try:
            payload = response.json()
            if not isinstance(payload, Mapping):
                raise TypeError
            raw_segments = payload["segments"]
            if not isinstance(raw_segments, Sequence) or isinstance(
                raw_segments, (str, bytes)
            ):
                raise TypeError
            segments = tuple(self._map_segment(item) for item in raw_segments)
            language_value = payload.get("language")
            language = str(language_value) if language_value else None
            return build_result(
                segments=segments,
                language=language,
                model_name=self.config.model_name,
                mode=self.mode,
                model_info={
                    "base_url": self.base_url,
                    "response_format": "verbose_json",
                },
            )
        except (KeyError, TypeError, ValueError, ASRResultError):
            raise RemoteASRError("Remote ASR returned an invalid transcription result") from None

    @staticmethod
    def _map_segment(value: object) -> ASRSegmentData:
        if not isinstance(value, Mapping):
            raise TypeError
        start = value["start"]
        end = value["end"]
        text = value["text"]
        if (
            isinstance(start, bool)
            or not isinstance(start, Real)
            or not math.isfinite(float(start))
            or isinstance(end, bool)
            or not isinstance(end, Real)
            or not math.isfinite(float(end))
            or not isinstance(text, str)
            or not text.strip()
        ):
            raise TypeError
        confidence_value = value.get("confidence")
        if confidence_value is not None and (
            isinstance(confidence_value, bool)
            or not isinstance(confidence_value, Real)
            or not math.isfinite(float(confidence_value))
        ):
            raise TypeError
        confidence = float(confidence_value) if confidence_value is not None else None
        return ASRSegmentData(
            start_ms=round(float(start) * 1000),
            end_ms=round(float(end) * 1000),
            text=text,
            confidence=confidence,
        )

    def _snapshot(
        self, path: Path, cancellation_check: Callable[[], bool]
    ) -> tuple[Path, str]:
        digest = hashlib.sha256()
        temp_root = self.runtime_root / "temp"
        temp_root.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=temp_root, suffix=".wav", delete=False) as handle:
            snapshot = Path(handle.name)
            try:
                with path.open("rb") as audio_file:
                    for chunk in iter(lambda: audio_file.read(1024 * 1024), b""):
                        self._checkpoint(cancellation_check)
                        digest.update(chunk)
                        handle.write(chunk)
            except BaseException:
                snapshot.unlink(missing_ok=True)
                raise
        return snapshot, digest.hexdigest()

    def _redact(self, value: str) -> str:
        sanitized = value.replace(self.config.api_key.get_secret_value(), "<redacted>")
        sanitized = re.sub(r"(?i)bearer\s+[^\s&]+", "Bearer <redacted>", sanitized)
        sanitized = re.sub(
            r"(?i)(api[_-]?key|authorization|cookie)([=:\s]+)([^\s&]+)",
            r"\1\2<redacted>",
            sanitized,
        )
        return sanitized[:1000]

    @staticmethod
    def _checkpoint(cancellation_check: Callable[[], bool]) -> None:
        if cancellation_check():
            raise ASRCancelledError("Remote ASR was cancelled")

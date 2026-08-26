from __future__ import annotations

import secrets
from dataclasses import dataclass
from threading import Lock
from urllib.parse import SplitResult, urlsplit, urlunsplit

from app.asr.errors import ASRConfigurationError, UploadApprovalError


@dataclass(frozen=True, slots=True)
class _UploadApproval:
    task_id: int
    audio_checksum: str
    base_url: str
    model_name: str
    upload_type: str


def normalize_base_url(base_url: str) -> str:
    parsed = urlsplit(base_url.strip())
    if (
        parsed.scheme.casefold() not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ASRConfigurationError("ASR Base URL is invalid")
    hostname = parsed.hostname.casefold()
    if ":" in hostname:
        hostname = f"[{hostname}]"
    netloc = hostname if parsed.port is None else f"{hostname}:{parsed.port}"
    normalized = SplitResult(
        scheme=parsed.scheme.casefold(),
        netloc=netloc,
        path=parsed.path.rstrip("/"),
        query="",
        fragment="",
    )
    return urlunsplit(normalized)


class UploadApprovalGate:
    def __init__(self) -> None:
        self._approvals: dict[str, _UploadApproval] = {}
        self._lock = Lock()

    def issue(
        self,
        *,
        task_id: int,
        audio_checksum: str,
        base_url: str,
        model_name: str,
        approved: bool,
    ) -> str:
        if not approved:
            raise UploadApprovalError("Audio upload was not approved")
        approval = _UploadApproval(
            task_id=task_id,
            audio_checksum=audio_checksum,
            base_url=normalize_base_url(base_url),
            model_name=model_name.strip(),
            upload_type="audio",
        )
        if not approval.audio_checksum or not approval.model_name:
            raise UploadApprovalError("Upload approval fields cannot be empty")
        approval_id = secrets.token_urlsafe(32)
        with self._lock:
            self._approvals[approval_id] = approval
        return approval_id

    def consume(
        self,
        approval_id: str,
        *,
        task_id: int,
        audio_checksum: str,
        base_url: str,
        model_name: str,
        upload_type: str,
    ) -> None:
        with self._lock:
            approval = self._approvals.pop(approval_id, None)
        if approval is None:
            raise UploadApprovalError("Upload approval is invalid or already consumed")
        expected = _UploadApproval(
            task_id=task_id,
            audio_checksum=audio_checksum,
            base_url=normalize_base_url(base_url),
            model_name=model_name.strip(),
            upload_type=upload_type,
        )
        if approval != expected:
            raise UploadApprovalError("Upload approval does not match this request")

from __future__ import annotations

from collections.abc import Callable

from app.asr.base import ASREngine
from app.asr.errors import ASRCancelledError, LocalASRError
from app.asr.repository import ASRRepository
from app.asr.types import ASRRequest, ASRResult
from app.asr.validation import validate_result


class ASRService:
    def __init__(
        self,
        primary: ASREngine,
        repository: ASRRepository,
        *,
        fallback: ASREngine | None = None,
        allow_api_fallback: bool = False,
        upload_approval_issuer: Callable[[ASRRequest], str] | None = None,
    ) -> None:
        self.primary = primary
        self.repository = repository
        self.fallback = fallback
        self.allow_api_fallback = allow_api_fallback
        self.upload_approval_issuer = upload_approval_issuer

    def run(
        self,
        request: ASRRequest,
        *,
        upload_approval_id: str | None = None,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> ASRResult:
        cancellation_check = cancel_requested or (lambda: False)
        self._checkpoint(cancellation_check)
        if upload_approval_id is None and self.upload_approval_issuer is not None:
            upload_approval_id = self.upload_approval_issuer(request)
        try:
            result = self.primary.transcribe(
                request,
                cancel_requested=cancellation_check,
                upload_approval_id=upload_approval_id,
            )
        except LocalASRError:
            if not self.allow_api_fallback or self.fallback is None:
                raise
            self._checkpoint(cancellation_check)
            result = self.fallback.transcribe(
                request,
                cancel_requested=cancellation_check,
                upload_approval_id=upload_approval_id,
            )

        self._checkpoint(cancellation_check)
        result = validate_result(result)
        self.repository.replace_result(request.video_id, result)
        return result

    @staticmethod
    def _checkpoint(cancellation_check: Callable[[], bool]) -> None:
        if cancellation_check():
            raise ASRCancelledError("ASR processing was cancelled")

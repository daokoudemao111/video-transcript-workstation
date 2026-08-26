from app.asr.approval import UploadApprovalGate, normalize_base_url
from app.asr.base import ASREngine, LocalASRBackend, LocalBackendResult
from app.asr.errors import (
    ASRCancelledError,
    ASRConfigurationError,
    ASRError,
    ASRInputError,
    ASRPersistenceError,
    ASRResultError,
    LocalASRComponentMissingError,
    LocalASRCudaError,
    LocalASRError,
    LocalASRInferenceError,
    RemoteASRError,
    UploadApprovalError,
    UploadApprovalRequiredError,
)
from app.asr.faster_whisper_backend import FasterWhisperBackend
from app.asr.local import LocalASREngine, resolve_local_config
from app.asr.remote import OpenAICompatibleASREngine
from app.asr.repository import ASRRepository
from app.asr.service import ASRService
from app.asr.types import (
    ASRRequest,
    ASRResult,
    ASRSegmentData,
    LocalASRConfig,
    OpenAIASRConfig,
)
from app.asr.validation import (
    build_result,
    normalize_segments,
    validate_audio_path,
    validate_result,
)
from app.asr.volcengine import VolcengineASRConfig, VolcengineASREngine

__all__ = [
    "ASRCancelledError",
    "ASRConfigurationError",
    "ASREngine",
    "ASRError",
    "ASRInputError",
    "ASRPersistenceError",
    "ASRRepository",
    "ASRRequest",
    "ASRResult",
    "ASRResultError",
    "ASRSegmentData",
    "ASRService",
    "FasterWhisperBackend",
    "LocalASRBackend",
    "LocalASRComponentMissingError",
    "LocalASRConfig",
    "LocalASRCudaError",
    "LocalASREngine",
    "LocalASRError",
    "LocalASRInferenceError",
    "LocalBackendResult",
    "OpenAIASRConfig",
    "OpenAICompatibleASREngine",
    "RemoteASRError",
    "UploadApprovalError",
    "UploadApprovalGate",
    "UploadApprovalRequiredError",
    "VolcengineASRConfig",
    "VolcengineASREngine",
    "build_result",
    "normalize_base_url",
    "normalize_segments",
    "resolve_local_config",
    "validate_audio_path",
    "validate_result",
]

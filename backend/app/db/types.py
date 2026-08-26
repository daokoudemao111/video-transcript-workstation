from enum import Enum


class Platform(str, Enum):
    BILIBILI = "bilibili"
    DOUYIN = "douyin"


class TaskStatus(str, Enum):
    WAITING = "waiting"
    PROCESSING = "processing"
    PAUSED = "paused"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class EngineKind(str, Enum):
    ASR = "asr"
    LLM = "llm"


class EngineMode(str, Enum):
    LOCAL = "local"
    OPENAI_COMPATIBLE = "openai_compatible"


class ConflictStatus(str, Enum):
    PENDING = "pending"
    RESOLVED = "resolved"


class ArtifactKind(str, Enum):
    VIDEO = "video"
    AUDIO = "audio"
    SUBTITLE = "subtitle"
    INTERMEDIATE = "intermediate"

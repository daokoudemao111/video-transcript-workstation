class PipelineError(RuntimeError):
    """Base error for the local transcription pipeline."""


class PipelineUnavailableError(PipelineError):
    """Raised when required local components are not ready."""


class PipelinePersistenceError(PipelineError):
    """Raised when pipeline-owned database state cannot be saved safely."""


class PipelineStageError(PipelineError):
    """Raised when an expected processing stage fails with a user-safe message."""

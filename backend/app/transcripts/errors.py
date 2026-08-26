class TranscriptError(RuntimeError):
    pass


class TranscriptNotFoundError(TranscriptError):
    pass


class TranscriptValidationError(TranscriptError):
    pass


class TranscriptPersistenceError(TranscriptError):
    pass


class FusionError(RuntimeError):
    """Base error for deterministic subtitle and ASR fusion."""


class FusionInputError(FusionError):
    pass


class FusionAlignmentError(FusionError):
    pass


class FusionPersistenceError(FusionError):
    pass


class FusionCancelledError(FusionError):
    pass

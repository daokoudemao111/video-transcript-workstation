class ASRError(RuntimeError):
    pass


class ASRConfigurationError(ASRError):
    pass


class ASRInputError(ASRError):
    pass


class ASRResultError(ASRError):
    pass


class ASRCancelledError(ASRError):
    pass


class LocalASRError(ASRError):
    pass


class LocalASRComponentMissingError(LocalASRError):
    pass


class LocalASRInferenceError(LocalASRError):
    pass


class LocalASRCudaError(LocalASRInferenceError):
    pass


class UploadApprovalError(ASRError):
    pass


class UploadApprovalRequiredError(UploadApprovalError):
    pass


class RemoteASRError(ASRError):
    pass


class ASRPersistenceError(ASRError):
    pass

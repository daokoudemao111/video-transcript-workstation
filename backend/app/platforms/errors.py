class PlatformError(RuntimeError):
    """Base error safe to show to the local user."""


class UnsupportedPlatformError(PlatformError):
    pass


class InvalidVideoUrlError(PlatformError):
    pass


class VideoNotFoundError(PlatformError):
    pass


class PlatformAccessDeniedError(PlatformError):
    pass


class PlatformLoginRequiredError(PlatformError):
    pass


class PlatformVerificationRequiredError(PlatformError):
    pass


class PlatformRateLimitedError(PlatformError):
    pass


class PlatformTimeoutError(PlatformError):
    pass


class PlatformResponseError(PlatformError):
    pass


class UnsafeRedirectError(PlatformError):
    pass


class ResolverFailure(RuntimeError):
    def __init__(self, code: str, diagnostic: str) -> None:
        super().__init__(diagnostic)
        self.code = code


def platform_error_message(error: PlatformError) -> str:
    if isinstance(error, UnsafeRedirectError):
        return "短链接跳转地址不安全，已阻止访问"
    if isinstance(error, InvalidVideoUrlError):
        return "视频链接格式无效，请检查后重试"

    message = str(error)
    if any("\u4e00" <= character <= "\u9fff" for character in message):
        return message

    messages = {
        UnsupportedPlatformError: "暂不支持此视频链接",
        VideoNotFoundError: "未找到该视频，或视频已被删除",
        PlatformAccessDeniedError: "当前无权访问该视频",
        PlatformLoginRequiredError: "需要先登录平台后再访问该视频",
        PlatformVerificationRequiredError: "平台要求人工完成安全验证",
        PlatformRateLimitedError: "平台请求过于频繁，请稍后重试",
        PlatformTimeoutError: "获取视频信息超时，请检查网络、登录状态或 Cookie 后重试",
        PlatformResponseError: "平台返回异常，请稍后重试",
    }
    for error_type, user_message in messages.items():
        if isinstance(error, error_type):
            return user_message
    return "视频链接处理失败，请稍后重试"

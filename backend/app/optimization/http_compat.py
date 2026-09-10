from __future__ import annotations

import re
from collections.abc import Mapping

import httpx

FALLBACK_STATUS_CODES = frozenset({400, 404, 405})
_MAX_DETAIL_LENGTH = 240
_SENSITIVE_PATTERNS = (
    re.compile(r"(?i)authorization\s*[:=]\s*bearer\s+\S+"),
    re.compile(r"(?i)bearer\s+\S+"),
    re.compile(r"(?i)(api[_ -]?key|token|cookie)\s*[:=]\s*\S+"),
)


def should_fallback(status_code: int) -> bool:
    return status_code in FALLBACK_STATUS_CODES


def provider_error_message(response: httpx.Response, api_key: str) -> str:
    base = _status_message(response.status_code)
    detail = _safe_json_detail(response, api_key)
    suffix = f"：{detail}" if detail else ""
    return f"{base}（HTTP {response.status_code}）{suffix}"


def _status_message(status_code: int) -> str:
    if status_code in {401, 403}:
        return "文稿优化 API 密钥无效或无权限"
    if status_code in {402, 429}:
        return "文稿优化 API 额度不足或请求过于频繁"
    if status_code in {400, 404}:
        return "文稿优化模型不存在或配置无效"
    if status_code >= 500:
        return "文稿优化服务暂时不可用"
    return "文稿优化请求被服务拒绝"


def _safe_json_detail(response: httpx.Response, api_key: str) -> str:
    try:
        payload = response.json()
    except (ValueError, UnicodeDecodeError):
        return ""
    if not isinstance(payload, Mapping):
        return ""

    error = payload.get("error")
    source = error if isinstance(error, Mapping) else payload
    values = [_safe_scalar(source.get(name)) for name in ("type", "code", "message")]
    unique = list(dict.fromkeys(value for value in values if value))
    if not unique:
        return ""

    detail = "；".join(unique)
    if api_key:
        detail = detail.replace(api_key, "[REDACTED]")
    for pattern in _SENSITIVE_PATTERNS:
        detail = pattern.sub("[REDACTED]", detail)
    detail = " ".join(detail.split())
    return detail[:_MAX_DETAIL_LENGTH].rstrip()


def _safe_scalar(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""

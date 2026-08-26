from __future__ import annotations

import json
from dataclasses import dataclass
from urllib.parse import urlsplit

from pydantic import SecretStr


@dataclass(frozen=True, slots=True)
class EngineRuntimeChoice:
    mode: str
    provider: str = "local"
    base_url: str | None = None
    model: str | None = None
    app_id: str | None = None
    resource_id: str | None = None
    api_key: SecretStr | None = None
    allow_upload: bool = False


@dataclass(frozen=True, slots=True)
class EngineRuntimeConfig:
    asr: EngineRuntimeChoice
    llm: EngineRuntimeChoice

    @classmethod
    def local(cls) -> EngineRuntimeConfig:
        return cls(EngineRuntimeChoice("local"), EngineRuntimeChoice("local"))

    @classmethod
    def from_json(
        cls,
        payload: str | None,
        *,
        asr_api_key: str | None,
        llm_api_key: str | None,
    ) -> EngineRuntimeConfig:
        if not payload:
            return cls.local()
        try:
            data = json.loads(payload)
            if not isinstance(data, dict):
                raise TypeError
            return cls(
                _parse_choice(
                    data.get("asr"),
                    asr_api_key,
                    upload_capable=True,
                    provider_capable=True,
                ),
                _parse_choice(
                    data.get("llm"),
                    llm_api_key,
                    upload_capable=False,
                    provider_capable=False,
                ),
            )
        except (TypeError, ValueError, json.JSONDecodeError) as error:
            raise ValueError(f"桌面引擎配置无效：{error}") from error


def _parse_choice(
    value: object,
    api_key: str | None,
    *,
    upload_capable: bool,
    provider_capable: bool,
) -> EngineRuntimeChoice:
    if not isinstance(value, dict):
        raise TypeError("引擎配置必须是对象")
    mode = value.get("mode")
    if mode == "local":
        return EngineRuntimeChoice("local")
    if mode != "api":
        raise ValueError("未知引擎模式")

    provider = str(value.get("provider") or "openai_compatible")
    allow_upload = bool(value.get("allow_upload")) if upload_capable else False
    if provider_capable and provider == "volcengine":
        app_id = str(value.get("app_id") or "").strip()
        resource_id = str(value.get("resource_id") or "").strip()
        if not app_id or not api_key:
            raise ValueError("火山引擎 APP ID 和 Access Token 不能为空")
        if resource_id != "volc.seedasr.auc":
            raise ValueError("火山引擎资源 ID 必须是 volc.seedasr.auc")
        return EngineRuntimeChoice(
            "api",
            provider="volcengine",
            app_id=app_id,
            resource_id=resource_id,
            api_key=SecretStr(api_key),
            allow_upload=allow_upload,
        )
    if provider != "openai_compatible":
        raise ValueError("未知 API 服务商")

    base_url = str(value.get("base_url") or "").rstrip("/")
    model = str(value.get("model") or "").strip()
    parsed = urlsplit(base_url)
    loopback_http = parsed.scheme == "http" and parsed.hostname in {
        "127.0.0.1",
        "localhost",
        "::1",
    }
    if (parsed.scheme != "https" and not loopback_http):
        raise ValueError("远程 API 地址必须使用 HTTPS")
    if not parsed.hostname or not model or not api_key:
        raise ValueError("API 地址、模型和密钥不能为空")
    return EngineRuntimeChoice(
        "api",
        provider="openai_compatible",
        base_url=base_url,
        model=model,
        api_key=SecretStr(api_key),
        allow_upload=allow_upload,
    )

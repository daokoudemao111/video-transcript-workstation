from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest
from app.engine_config import EngineRuntimeChoice
from app.optimization.client import (
    OPTIMIZATION_SCHEMA,
    SYSTEM_PROMPT,
    OnlineOptimizationClient,
    OptimizationError,
)
from app.optimization.http_compat import provider_error_message, should_fallback
from app.optimization.types import parse_optimization
from pydantic import SecretStr

VALID_PAYLOAD = {
    "summary": "总结",
    "chapters": [
        {
            "start_ms": 0,
            "end_ms": 1000,
            "title": "开场",
            "description": "介绍主题",
        }
    ],
    "article": "整理后的正文",
}
VALID_JSON = json.dumps(VALID_PAYLOAD, ensure_ascii=False)


def test_compatibility_statuses_fall_back() -> None:
    assert should_fallback(400) is True
    assert should_fallback(404) is True
    assert should_fallback(405) is True
    assert should_fallback(401) is False
    assert should_fallback(429) is False
    assert should_fallback(500) is False


def test_provider_error_keeps_safe_json_reason_and_redacts_credentials() -> None:
    secret = "sk-local-secret-value"
    response = httpx.Response(
        400,
        json={
            "error": {
                "type": "invalid_request_error",
                "code": "unsupported_parameter",
                "message": f"bad request Authorization: Bearer {secret}",
            }
        },
    )

    message = provider_error_message(response, secret)

    assert "HTTP 400" in message
    assert "unsupported_parameter" in message
    assert "invalid_request_error" in message
    assert secret not in message
    assert "Bearer" not in message


def test_provider_error_does_not_echo_html_or_oversized_text() -> None:
    response = httpx.Response(400, text="<html>proxy diagnostic secret dump</html>")

    assert provider_error_message(response, "secret") == (
        "文稿优化模型不存在或配置无效（HTTP 400）"
    )


def make_client(
    transport: Callable[[httpx.Request], httpx.Response],
) -> OnlineOptimizationClient:
    config = EngineRuntimeChoice(
        mode="api",
        provider="openai_compatible",
        base_url="https://api.example/v1",
        model="demo-model",
        api_key=SecretStr("top-secret-token"),
    )
    return OnlineOptimizationClient(config, httpx.Client(transport=httpx.MockTransport(transport)))


def test_responses_success_uses_required_payload_auth_and_timeout() -> None:
    def transport(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.example/v1/responses"
        assert request.headers["Authorization"] == "Bearer top-secret-token"
        assert request.extensions["timeout"] == {
            "connect": 180.0,
            "read": 180.0,
            "write": 180.0,
            "pool": 180.0,
        }
        payload = json.loads(request.content)
        assert payload["model"] == "demo-model"
        assert payload["input"] == [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "input"},
            ]
        assert payload["text"]["format"] == {
            "type": "json_schema",
            "name": "optimized_transcript",
            "schema": OPTIMIZATION_SCHEMA,
        }
        return httpx.Response(200, json={"output_text": VALID_JSON}, request=request)

    result = make_client(transport).generate("input")

    assert result.summary == "总结"
    assert result.chapters[0].title == "开场"
    assert result.article == "整理后的正文"


def test_responses_nested_output_text_is_supported() -> None:
    def transport(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"output": [{"content": [{"type": "output_text", "text": VALID_JSON}]}]},
            request=request,
        )

    assert make_client(transport).generate("input").summary == "总结"


@pytest.mark.parametrize("status_code", [400, 404, 405])
def test_unsupported_responses_falls_back_once_to_chat_completions(
    status_code: int,
) -> None:
    seen: list[str] = []

    def transport(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if str(request.url).endswith("/responses"):
            return httpx.Response(status_code, request=request)
        assert json.loads(request.content) == {
            "model": "demo-model",
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "input"},
            ],
            "response_format": {"type": "json_object"},
        }
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": VALID_JSON}}]},
            request=request,
        )

    result = make_client(transport).generate("input")

    assert seen == [
        "https://api.example/v1/responses",
        "https://api.example/v1/chat/completions",
    ]
    assert result.summary == "总结"


@pytest.mark.parametrize(
    ("status_code", "message"),
    [
        (401, "文稿优化 API 密钥无效或无权限"),
        (429, "文稿优化 API 额度不足或请求过于频繁"),
        (500, "文稿优化服务暂时不可用"),
    ],
)
def test_non_unsupported_errors_never_fall_back(status_code: int, message: str) -> None:
    seen: list[str] = []

    def transport(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(
            status_code,
            text="provider body top-secret-token Bearer top-secret-token",
            request=request,
        )

    expected = f"{message}（HTTP {status_code}）"
    with pytest.raises(OptimizationError, match=f"^{expected}$") as caught:
        make_client(transport).generate("input")

    assert seen == ["https://api.example/v1/responses"]
    assert "top-secret-token" not in str(caught.value)
    assert "provider body" not in str(caught.value)


def test_timeout_never_falls_back_or_leaks_token() -> None:
    seen: list[str] = []

    def transport(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        raise httpx.ReadTimeout("Bearer top-secret-token", request=request)

    with pytest.raises(OptimizationError, match="^文稿优化请求超时，请稍后重试$") as caught:
        make_client(transport).generate("input")

    assert seen == ["https://api.example/v1/responses"]
    assert "top-secret-token" not in str(caught.value)


def test_single_markdown_json_fence_is_stripped() -> None:
    def transport(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"output_text": f"```json\n{VALID_JSON}\n```"},
            request=request,
        )

    assert make_client(transport).generate("input").article == "整理后的正文"


@pytest.mark.parametrize(
    "provider_payload",
    [
        {"output_text": "not json"},
        {"output": [{"content": [{"text": 123}]}]},
    ],
)
def test_malformed_provider_result_is_rejected_without_raw_body(
    provider_payload: object,
) -> None:
    def transport(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=provider_payload, request=request)

    with pytest.raises(OptimizationError, match="^文稿优化服务返回了无效结果$") as caught:
        make_client(transport).generate("input")

    assert "not json" not in str(caught.value)


def test_invalid_first_result_is_repaired_once() -> None:
    prompts: list[str] = []

    def transport(request: httpx.Request) -> httpx.Response:
        prompt = json.loads(request.content)["input"][1]["content"]
        prompts.append(prompt)
        content = "not json" if len(prompts) == 1 else VALID_JSON
        return httpx.Response(200, json={"output_text": content}, request=request)

    result = make_client(transport).generate("input")

    assert result.article == VALID_PAYLOAD["article"]
    assert len(prompts) == 2
    assert "完整重新生成" in prompts[1]
    assert "input" in prompts[1]


@pytest.mark.parametrize("first_payload", [{}, {"output": []}])
def test_empty_success_envelope_retries_from_original_asr(first_payload: object) -> None:
    prompts: list[str] = []

    def transport(request: httpx.Request) -> httpx.Response:
        prompt = json.loads(request.content)["input"][1]["content"]
        prompts.append(prompt)
        payload = first_payload if len(prompts) == 1 else {"output_text": VALID_JSON}
        return httpx.Response(200, json=payload, request=request)

    assert make_client(transport).generate("原始 ASR 全文").summary == "总结"
    assert len(prompts) == 2
    assert "原始 ASR 全文" in prompts[1]
    assert "完整重新生成" in prompts[1]


@pytest.mark.parametrize("value", ["...", "……", "---", "暂无", "待补充"])
def test_placeholder_only_optimization_is_rejected(value: str) -> None:
    payload = {**VALID_PAYLOAD, "summary": value, "article": value}
    with pytest.raises(OptimizationError, match="无效结果"):
        OnlineOptimizationClient._parse_result(json.dumps(payload, ensure_ascii=False))


def test_invalid_content_retries_from_original_asr_instead_of_repairing_bad_output() -> None:
    prompts: list[str] = []
    invalid = json.dumps({**VALID_PAYLOAD, "summary": "...", "article": "..."})

    def transport(request: httpx.Request) -> httpx.Response:
        prompt = json.loads(request.content)["input"][1]["content"]
        prompts.append(prompt)
        content = invalid if len(prompts) == 1 else VALID_JSON
        return httpx.Response(200, json={"output_text": content}, request=request)

    assert make_client(transport).generate("原始 ASR 全文").article == "整理后的正文"
    assert len(prompts) == 2
    assert "原始 ASR 全文" in prompts[1]
    assert invalid not in prompts[1]
    assert "完整重新生成" in prompts[1]


def test_previously_saved_placeholder_result_is_treated_as_unavailable() -> None:
    saved = json.dumps({"version": 1, **VALID_PAYLOAD, "summary": "...", "article": "..."})
    assert parse_optimization(saved) == (None, False)
    assert parse_optimization("...") == (None, False)


def test_invalid_or_overlapping_chapters_trigger_full_regeneration() -> None:
    payload = {
        "summary": "总结仍然有效",
        "chapters": [
            {
                "start_ms": "0",
                "end_ms": "1000",
                "title": "开场",
                "description": "有效章节",
            },
            {
                "start_ms": 500,
                "end_ms": 1500,
                "title": "重叠章节",
                "description": "应当跳过",
            },
            {
                "start_ms": "00:02",
                "end_ms": 3000,
                "title": "错误时间",
                "description": "应当跳过",
            },
            {"unexpected": "shape"},
        ],
        "article": "这篇整理正文不能因为章节异常而丢失。",
    }

    prompts: list[str] = []

    def transport(request: httpx.Request) -> httpx.Response:
        prompts.append(json.loads(request.content)["input"][1]["content"])
        content = json.dumps(payload) if len(prompts) == 1 else VALID_JSON
        return httpx.Response(200, json={"output_text": content}, request=request)

    result = make_client(transport).generate("input")

    assert len(prompts) == 2
    assert "完整重新生成" in prompts[1]
    assert result.summary == "总结"
    assert result.article == "整理后的正文"
    assert [chapter.title for chapter in result.chapters] == ["开场"]


@pytest.mark.parametrize("extra_location", ["top", "chapter"])
def test_extra_model_fields_trigger_full_regeneration(extra_location: str) -> None:
    invalid = json.loads(VALID_JSON)
    if extra_location == "top":
        invalid["extra"] = "unexpected"
    else:
        invalid["chapters"][0]["extra"] = "unexpected"
    prompts: list[str] = []

    def transport(request: httpx.Request) -> httpx.Response:
        prompts.append(json.loads(request.content)["input"][1]["content"])
        content = json.dumps(invalid) if len(prompts) == 1 else VALID_JSON
        return httpx.Response(200, json={"output_text": content}, request=request)

    assert make_client(transport).generate("原始 ASR").summary == "总结"
    assert len(prompts) == 2


def test_missing_model_error_is_sanitized() -> None:
    def transport(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            text='{"error":"model demo-model missing","token":"top-secret-token"}',
            request=request,
        )

    with pytest.raises(
        OptimizationError,
        match="^文稿优化模型不存在或配置无效（HTTP 400）$",
    ) as caught:
        make_client(transport).generate("input")

    assert "demo-model" not in str(caught.value)
    assert "top-secret-token" not in str(caught.value)


@pytest.mark.parametrize(
    ("finish_reason", "expected"),
    [
        ("length", "文稿优化输出超过长度限制并被截断"),
        ("content_filter", "文稿优化内容被服务商拒绝"),
    ],
)
def test_chat_finish_reason_reports_specific_safe_error(
    finish_reason: str, expected: str
) -> None:
    def transport(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/responses"):
            return httpx.Response(400, request=request)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": finish_reason,
                        "message": {
                            "content": "top-secret-token raw provider output",
                        },
                    }
                ]
            },
            request=request,
        )

    with pytest.raises(OptimizationError, match=f"^{expected}$") as caught:
        make_client(transport).generate("input")

    assert "top-secret-token" not in str(caught.value)
    assert "provider output" not in str(caught.value)


def test_chat_reasoning_without_final_content_reports_missing_final_answer() -> None:
    def transport(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/responses"):
            return httpx.Response(400, request=request)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": "",
                            "reasoning_content": "top-secret-token private reasoning",
                        },
                    }
                ]
            },
            request=request,
        )

    with pytest.raises(
        OptimizationError, match="^文稿优化模型未返回最终正文$"
    ) as caught:
        make_client(transport).generate("input")

    assert "top-secret-token" not in str(caught.value)
    assert "private reasoning" not in str(caught.value)


def test_chat_content_parts_are_joined_without_using_reasoning() -> None:
    def transport(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/responses"):
            return httpx.Response(400, request=request)
        midpoint = len(VALID_JSON) // 2
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": [
                                {"type": "text", "text": VALID_JSON[:midpoint]},
                                {"type": "text", "text": VALID_JSON[midpoint:]},
                            ],
                            "reasoning_content": "must not be returned",
                        },
                    }
                ]
            },
            request=request,
        )

    result = make_client(transport).generate("input")

    assert result.article == "整理后的正文"

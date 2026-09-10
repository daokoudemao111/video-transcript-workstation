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


def test_section_methods_send_distinct_schemas_and_examples() -> None:
    schemas: dict[str, dict[str, object]] = {}
    examples: dict[str, str] = {}

    def transport(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        schema_format = payload["text"]["format"]
        schema = schema_format["schema"]
        section = schema_format["name"].removeprefix("optimized_")
        schemas[section] = schema
        examples[section] = payload["input"][1]["content"]
        content_by_section = {
            "summary": json.dumps({"summary": "独立总结"}, ensure_ascii=False),
            "chapters": json.dumps(
                {"chapters": VALID_PAYLOAD["chapters"]}, ensure_ascii=False
            ),
            "article": json.dumps({"article": "独立正文"}, ensure_ascii=False),
        }
        return httpx.Response(
            200, json={"output_text": content_by_section[section]}, request=request
        )

    client = make_client(transport)

    assert client.generate_summary("完整 ASR") == "独立总结"
    assert client.generate_chapters("完整 ASR")[0].title == "开场"
    assert client.generate_article("完整 ASR") == "独立正文"
    assert set(schemas) == {"summary", "chapters", "article"}
    assert schemas["summary"] == {
        "type": "object",
        "additionalProperties": False,
        "required": ["summary"],
        "properties": {"summary": {"type": "string", "minLength": 1}},
    }
    assert schemas["chapters"] == {
        "type": "object",
        "additionalProperties": False,
        "required": ["chapters"],
        "properties": {
            "chapters": OPTIMIZATION_SCHEMA["properties"]["chapters"],
        },
    }
    assert schemas["article"] == {
        "type": "object",
        "additionalProperties": False,
        "required": ["article"],
        "properties": {"article": {"type": "string", "minLength": 1}},
    }
    assert examples["summary"].endswith(
        '返回格式示例：{"summary":"视频的完整中文总结"}'
    )
    assert examples["chapters"].endswith(
        '返回格式示例：{"chapters":[{"start_ms":0,"end_ms":1000,'
        '"title":"章节标题","description":"章节说明"}]}'
    )
    assert examples["article"].endswith(
        '返回格式示例：{"article":"依据 ASR 整理的完整中文正文"}'
    )
    assert '"chapters"' not in examples["summary"]
    assert '"article"' not in examples["summary"]
    assert '"summary"' not in examples["chapters"]
    assert '"article"' not in examples["chapters"]
    assert '"summary"' not in examples["article"]
    assert '"chapters"' not in examples["article"]


def test_empty_summary_retries_only_summary_from_complete_original_asr() -> None:
    requests: list[dict[str, object]] = []
    original_asr = "[0-1000] 这是必须完整保留的原始 ASR。"

    def transport(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        requests.append(payload)
        content = '{"summary": ""}' if len(requests) == 1 else '{"summary": "有效总结"}'
        return httpx.Response(200, json={"output_text": content}, request=request)

    assert make_client(transport).generate_summary(original_asr) == "有效总结"
    assert len(requests) == 2
    assert [item["text"]["format"]["name"] for item in requests] == [
        "optimized_summary",
        "optimized_summary",
    ]
    assert original_asr in requests[1]["input"][1]["content"]


def test_empty_chapters_retry_then_return_valid_chapters() -> None:
    calls = 0

    def transport(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        content = (
            '{"chapters": []}'
            if calls == 1
            else json.dumps(
                {"chapters": VALID_PAYLOAD["chapters"]}, ensure_ascii=False
            )
        )
        return httpx.Response(200, json={"output_text": content}, request=request)

    chapters = make_client(transport).generate_chapters("完整 ASR")

    assert calls == 2
    assert [chapter.title for chapter in chapters] == ["开场"]


def test_persistent_empty_chapters_report_chapter_generation_failure() -> None:
    calls = 0

    def transport(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200, json={"output_text": '{"chapters": []}'}, request=request
        )

    with pytest.raises(OptimizationError, match="^章节生成："):
        make_client(transport).generate_chapters("完整 ASR")

    assert calls == 3


def test_malformed_chapter_structure_reports_chapter_generation() -> None:
    malformed = json.dumps(
        {"chapters": [{"start_ms": 0, "end_ms": 1000, "title": "缺少说明"}]},
        ensure_ascii=False,
    )
    calls = 0

    def transport(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"output_text": malformed}, request=request)

    with pytest.raises(OptimizationError, match="^章节生成：") as caught:
        make_client(transport).generate_chapters("完整 ASR")

    assert calls == 3
    assert malformed not in str(caught.value)


def test_placeholder_article_is_rejected() -> None:
    calls = 0

    def transport(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={"output_text": json.dumps({"article": "暂无"}, ensure_ascii=False)},
            request=request,
        )

    with pytest.raises(OptimizationError, match="^正文生成："):
        make_client(transport).generate_article("完整 ASR")

    assert calls == 3


def test_section_retry_keeps_original_asr_and_excludes_first_raw_response() -> None:
    prompts: list[str] = []
    original_asr = "[0-1000] 不能截断的完整 ASR 正文。"
    first_raw_response = '{"article": ""}'

    def transport(request: httpx.Request) -> httpx.Response:
        prompt = json.loads(request.content)["input"][1]["content"]
        prompts.append(prompt)
        content = first_raw_response if len(prompts) == 1 else '{"article": "有效正文"}'
        return httpx.Response(200, json={"output_text": content}, request=request)

    assert make_client(transport).generate_article(original_asr) == "有效正文"
    assert len(prompts) == 2
    assert original_asr in prompts[1]
    assert first_raw_response not in prompts[1]


def test_section_request_falls_back_to_chat_completions() -> None:
    urls: list[str] = []

    def transport(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        if str(request.url).endswith("/responses"):
            return httpx.Response(400, request=request)
        payload = json.loads(request.content)
        assert payload["response_format"] == {"type": "json_object"}
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"article": "兼容正文"}'}}]},
            request=request,
        )

    assert make_client(transport).generate_article("完整 ASR") == "兼容正文"
    assert urls == [
        "https://api.example/v1/responses",
        "https://api.example/v1/chat/completions",
    ]


def test_section_provider_error_is_not_retried() -> None:
    calls = 0

    def transport(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429, request=request)

    with pytest.raises(OptimizationError, match="^摘要生成："):
        make_client(transport).generate_summary("完整 ASR")

    assert calls == 1


@pytest.mark.parametrize(
    "invalid_content",
    [
        '说明前缀{"summary":"错误接受的总结"}',
        '{"summary":"错误接受的总结"}说明尾缀',
        '{"summary":"错误接受的总结"}{"article":"额外对象"}',
    ],
)
def test_section_json_wrapper_retries_once_from_complete_original_asr(
    invalid_content: str,
) -> None:
    prompts: list[str] = []
    original_asr = "[0-1000] 不得裁剪的完整原始 ASR。"

    def transport(request: httpx.Request) -> httpx.Response:
        prompt = json.loads(request.content)["input"][1]["content"]
        prompts.append(prompt)
        content = invalid_content if len(prompts) == 1 else '{"summary":"有效总结"}'
        return httpx.Response(200, json={"output_text": content}, request=request)

    assert make_client(transport).generate_summary(original_asr) == "有效总结"
    assert len(prompts) == 2
    assert original_asr in prompts[1]
    assert invalid_content not in prompts[1]


def test_numeric_string_chapter_timestamps_retry_then_report_chapter_generation() -> None:
    invalid = json.dumps(
        {
            "chapters": [
                {
                    "start_ms": "0",
                    "end_ms": "1000",
                    "title": "开场",
                    "description": "章节说明",
                }
            ]
        },
        ensure_ascii=False,
    )
    calls = 0

    def transport(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"output_text": invalid}, request=request)

    with pytest.raises(OptimizationError, match="^章节生成："):
        make_client(transport).generate_chapters("完整 ASR")

    assert calls == 3


def test_invalid_responses_sections_fall_back_to_chat_with_complete_original_asr() -> None:
    endpoints: list[str] = []
    prompts: list[str] = []
    original_asr = "  [0-1000] 必须逐字保留的完整原始 ASR。\n[1000-2000] 第二段。  "

    def transport(request: httpx.Request) -> httpx.Response:
        endpoint = request.url.path
        payload = json.loads(request.content)
        endpoints.append(endpoint)
        prompts.append(
            payload["input"][1]["content"]
            if endpoint == "/v1/responses"
            else payload["messages"][1]["content"]
        )
        if endpoint == "/v1/responses":
            return httpx.Response(
                200,
                json={"output_text": '{"summary": ""}'},
                request=request,
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"summary": "有效总结"}'}}]},
            request=request,
        )

    assert make_client(transport).generate_summary(original_asr) == "有效总结"
    assert endpoints == ["/v1/responses", "/v1/responses", "/v1/chat/completions"]
    assert all(original_asr in prompt for prompt in prompts)


def test_all_invalid_section_outputs_report_safe_labelled_error_after_chat_fallback() -> None:
    calls = 0
    raw_provider_output = "provider-only raw output must not be exposed"

    def transport(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if request.url.path == "/v1/responses":
            return httpx.Response(
                200,
                json={"output_text": '{"summary": ""}', "diagnostic": raw_provider_output},
                request=request,
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"summary": ""}',
                            "reasoning_content": raw_provider_output,
                        }
                    }
                ]
            },
            request=request,
        )

    with pytest.raises(OptimizationError, match="^摘要生成：") as caught:
        make_client(transport).generate_summary("完整 ASR")

    assert calls == 3
    assert raw_provider_output not in str(caught.value)


def test_incomplete_responses_retry_then_fall_back_for_only_the_current_section() -> None:
    endpoints: list[str] = []
    prompts: list[str] = []
    original_asr = "[0-1000] 必须完整保留的 ASR。\n[1000-2000] 后续原文。"
    raw_provider_output = "provider-only incomplete payload and reasoning"

    def transport(request: httpx.Request) -> httpx.Response:
        endpoint = request.url.path
        payload = json.loads(request.content)
        endpoints.append(endpoint)
        prompts.append(
            payload["input"][1]["content"]
            if endpoint == "/v1/responses"
            else payload["messages"][1]["content"]
        )
        if endpoint == "/v1/responses":
            return httpx.Response(
                200,
                json={
                    "status": "incomplete",
                    "output_text": '{"summary": "不得接受的部分结果"}',
                    "incomplete_details": {"reason": raw_provider_output},
                },
                request=request,
            )
        assert payload["response_format"] == {"type": "json_object"}
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"summary": "有效总结"}'}}]},
            request=request,
        )

    assert make_client(transport).generate_summary(original_asr) == "有效总结"
    assert endpoints == ["/v1/responses", "/v1/responses", "/v1/chat/completions"]
    assert all(original_asr in prompt for prompt in prompts)
    assert all(raw_provider_output not in prompt for prompt in prompts)


def test_responses_failed_status_is_terminal_without_exposing_payload() -> None:
    calls = 0
    raw_provider_output = "provider-only raw status payload"

    def transport(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "status": "failed",
                "output_text": '{"summary": "错误接受的总结"}',
                "error": {"message": raw_provider_output},
            },
            request=request,
        )

    with pytest.raises(OptimizationError, match="^摘要生成：") as caught:
        make_client(transport).generate_summary("完整 ASR")

    assert calls == 1
    assert raw_provider_output not in str(caught.value)

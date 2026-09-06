from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from itertools import pairwise
from typing import Any

import httpx

from app.engine_config import EngineRuntimeChoice
from app.optimization.http_compat import provider_error_message, should_fallback
from app.optimization.types import (
    OptimizationChapter,
    OptimizationResult,
    validate_optimization,
)

SYSTEM_PROMPT = """你是中文视频文字稿编辑。只能依据用户提供的 ASR 内容生成结果，不得虚构事实；
必须保留原文中的人名、专有名词、数字和单位。章节时间必须使用输入中的绝对毫秒时间。
只输出合法 JSON，不要输出 Markdown 或解释。JSON 必须且只能包含 summary、chapters、article 三个字段；
chapters 中每项必须且只能包含 start_ms、end_ms、title、description。所有文字字段必须使用中文。"""

OPTIMIZATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary", "chapters", "article"],
    "properties": {
        "summary": {"type": "string", "minLength": 1},
        "chapters": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["start_ms", "end_ms", "title", "description"],
                "properties": {
                    "start_ms": {"type": "integer", "minimum": 0},
                    "end_ms": {"type": "integer", "minimum": 1},
                    "title": {"type": "string", "minLength": 1},
                    "description": {"type": "string", "minLength": 1},
                },
            },
        },
        "article": {"type": "string", "minLength": 1},
    },
}


class OptimizationError(RuntimeError):
    pass


class InvalidOptimizationResponse(OptimizationError):
    pass


class OnlineOptimizationClient:
    def __init__(self, config: EngineRuntimeChoice, client: httpx.Client) -> None:
        if (
            config.mode != "api"
            or config.provider != "openai_compatible"
            or not config.base_url
            or not config.model
            or config.api_key is None
            or not config.api_key.get_secret_value()
        ):
            raise OptimizationError("文稿优化 API 配置无效")
        self._config = config
        self._client = client
        self._base_url = config.base_url.rstrip("/")

    def generate(self, prompt: str) -> OptimizationResult:
        try:
            return self._generate_and_parse(prompt)
        except InvalidOptimizationResponse:
            return self._generate_and_parse(
                prompt
                + "\n\n上一次返回未通过结构或内容质量校验。请重新依据上述原始 ASR "
                "完整重新生成 summary、chapters、article 三部分；不得使用省略号、暂无或待补充等占位内容。"
            )

    def _generate_and_parse(self, prompt: str) -> OptimizationResult:
        return self._parse_result(self._generate_content(prompt))

    def _generate_content(self, prompt: str) -> str:
        response = self._post(
            f"{self._base_url}/responses",
            {
                "model": self._config.model,
                "input": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": "optimized_transcript",
                        "schema": OPTIMIZATION_SCHEMA,
                    }
                },
                "max_output_tokens": 8192,
            },
        )
        if should_fallback(response.status_code):
            response = self._post(
                f"{self._base_url}/chat/completions",
                {
                    "model": self._config.model,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    "response_format": {"type": "json_object"},
                },
            )
            self._ensure_success(response)
            content = self._chat_content(response)
        else:
            self._ensure_success(response)
            content = self._responses_content(response)
        return content

    def _post(self, endpoint: str, payload: dict[str, Any]) -> httpx.Response:
        try:
            return self._client.post(
                endpoint,
                json=payload,
                headers={
                    "Authorization": (
                        f"Bearer {self._config.api_key.get_secret_value()}"  # type: ignore[union-attr]
                    )
                },
                timeout=180.0,
            )
        except httpx.TimeoutException:
            raise OptimizationError("文稿优化请求超时，请稍后重试") from None
        except httpx.HTTPError:
            raise OptimizationError("文稿优化服务暂时不可用") from None

    def _ensure_success(self, response: httpx.Response) -> None:
        if response.is_success:
            return
        api_key = self._config.api_key
        raise OptimizationError(
            provider_error_message(response, api_key.get_secret_value() if api_key else "")
        )

    @classmethod
    def _responses_content(cls, response: httpx.Response) -> str:
        payload = cls._response_json(response)
        output_text = payload.get("output_text")
        if isinstance(output_text, str):
            return output_text
        output = payload.get("output")
        if isinstance(output, Sequence) and not isinstance(output, (str, bytes)):
            texts: list[str] = []
            for item in output:
                if not isinstance(item, Mapping):
                    continue
                content = item.get("content")
                if not isinstance(content, Sequence) or isinstance(content, (str, bytes)):
                    continue
                for part in content:
                    if isinstance(part, Mapping) and isinstance(part.get("text"), str):
                        texts.append(part["text"])
            if texts:
                return "".join(texts)
        raise InvalidOptimizationResponse("文稿优化服务返回了无效结果")

    @classmethod
    def _chat_content(cls, response: httpx.Response) -> str:
        payload = cls._response_json(response)
        try:
            choice = payload["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError):
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果") from None
        if not isinstance(choice, Mapping) or not isinstance(message, Mapping):
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果")
        finish_reason = choice.get("finish_reason")
        if finish_reason == "length":
            raise OptimizationError("文稿优化输出超过长度限制并被截断")
        if finish_reason == "content_filter":
            raise OptimizationError("文稿优化内容被服务商拒绝")
        content = message.get("content")
        if isinstance(content, str):
            if content.strip():
                return content
            raise InvalidOptimizationResponse("文稿优化模型未返回最终正文")
        if isinstance(content, Sequence) and not isinstance(content, (str, bytes)):
            texts = [
                part["text"]
                for part in content
                if isinstance(part, Mapping)
                and part.get("type") in {"text", "output_text"}
                and isinstance(part.get("text"), str)
            ]
            if texts and "".join(texts).strip():
                return "".join(texts)
        if message.get("reasoning_content") is not None or content is None or content == "":
            raise InvalidOptimizationResponse("文稿优化模型未返回最终正文")
        raise InvalidOptimizationResponse("文稿优化服务返回了不支持的结果格式")

    @staticmethod
    def _response_json(response: httpx.Response) -> Mapping[str, Any]:
        try:
            payload = response.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果") from None
        if not isinstance(payload, Mapping):
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果")
        return payload

    @staticmethod
    def _parse_result(content: str) -> OptimizationResult:
        stripped = content.strip()
        if stripped.startswith("```") and stripped.endswith("```"):
            first_line, separator, remainder = stripped.partition("\n")
            if separator and first_line.casefold() in {"```", "```json"}:
                stripped = remainder[:-3].strip()
        try:
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                start = stripped.find("{")
                if start < 0:
                    raise
                payload, _end = json.JSONDecoder().raw_decode(stripped[start:])
            if not isinstance(payload, dict) or set(payload) != {
                "summary", "chapters", "article"
            }:
                raise ValueError
            raw_chapters = payload["chapters"]
            if not isinstance(raw_chapters, list):
                raise TypeError
            chapters: list[OptimizationChapter] = []
            for item in raw_chapters:
                if not isinstance(item, dict) or set(item) != {
                    "start_ms", "end_ms", "title", "description"
                }:
                    raise ValueError
                start_ms = item["start_ms"]
                end_ms = item["end_ms"]
                if isinstance(start_ms, str) and start_ms.isdecimal():
                    start_ms = int(start_ms)
                if isinstance(end_ms, str) and end_ms.isdecimal():
                    end_ms = int(end_ms)
                title = item["title"]
                description = item["description"]
                if (
                    type(start_ms) is not int
                    or type(end_ms) is not int
                    or start_ms < 0
                    or start_ms >= end_ms
                    or not isinstance(title, str)
                    or not title.strip()
                    or not isinstance(description, str)
                    or not description.strip()
                ):
                    raise ValueError
                chapters.append(
                    OptimizationChapter(
                        start_ms=start_ms,
                        end_ms=end_ms,
                        title=title,
                        description=description,
                    )
                )
            if any(
                chapter.start_ms < previous.end_ms
                for previous, chapter in pairwise(chapters)
            ):
                raise ValueError
            result = OptimizationResult(
                summary=payload["summary"],
                chapters=tuple(chapters),
                article=payload["article"],
            )
            validate_optimization(result)
            return result
        except (json.JSONDecodeError, TypeError, ValueError):
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果") from None

from __future__ import annotations

import json
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from itertools import pairwise
from typing import Any, TypeVar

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

SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary"],
    "properties": {"summary": {"type": "string", "minLength": 1}},
}

CHAPTERS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["chapters"],
    "properties": {"chapters": OPTIMIZATION_SCHEMA["properties"]["chapters"]},
}

ARTICLE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["article"],
    "properties": {"article": {"type": "string", "minLength": 1}},
}

SECTION_SYSTEM_PROMPT = """你是中文视频文字稿编辑。只能依据用户提供的 ASR 内容生成结果，
不得虚构事实；必须保留原文中的人名、专有名词、数字和单位。章节时间必须使用输入中的绝对毫秒时间。
只输出用户本次指定部分的合法 JSON，不要输出 Markdown 或解释。"""

_PLACEHOLDER_TEXT = frozenset(
    {"暂无", "暂无内容", "暂无总结", "待补充", "待完善", "无", "略", "省略"}
)
_SectionResult = TypeVar("_SectionResult")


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

    def generate_summary(self, prompt: str) -> str:
        return self._generate_section(
            prompt,
            section="summary",
            label="摘要",
            schema=SUMMARY_SCHEMA,
            example='{"summary":"视频的完整中文总结"}',
            parser=self._parse_summary,
        )

    def generate_chapters(self, prompt: str) -> tuple[OptimizationChapter, ...]:
        return self._generate_section(
            prompt,
            section="chapters",
            label="章节",
            schema=CHAPTERS_SCHEMA,
            example=(
                '{"chapters":[{"start_ms":0,"end_ms":1000,'
                '"title":"章节标题","description":"章节说明"}]}'
            ),
            parser=self._parse_chapters,
        )

    def generate_article(self, prompt: str) -> str:
        return self._generate_section(
            prompt,
            section="article",
            label="正文",
            schema=ARTICLE_SCHEMA,
            example='{"article":"依据 ASR 整理的完整中文正文"}',
            parser=self._parse_article,
        )

    def _generate_section(
        self,
        prompt: str,
        *,
        section: str,
        label: str,
        schema: dict[str, Any],
        example: str,
        parser: Callable[[str], _SectionResult],
    ) -> _SectionResult:
        last_error: InvalidOptimizationResponse | None = None
        for attempt in range(2):
            try:
                content = self._generate_content(
                    self._section_prompt(prompt, section, example, retry=bool(attempt)),
                    schema=schema,
                    schema_name=f"optimized_{section}",
                    system_prompt=SECTION_SYSTEM_PROMPT,
                )
                return parser(content)
            except InvalidOptimizationResponse as error:
                last_error = error
            except OptimizationError as error:
                raise OptimizationError(f"{label}生成：{error}") from None
        assert last_error is not None
        try:
            content = self._generate_content(
                self._section_prompt(prompt, section, example, retry=True),
                schema=schema,
                schema_name=f"optimized_{section}",
                system_prompt=SECTION_SYSTEM_PROMPT,
                force_chat=True,
            )
            return parser(content)
        except OptimizationError as error:
            raise OptimizationError(f"{label}生成：{error}") from None

    @staticmethod
    def _section_prompt(prompt: str, section: str, example: str, *, retry: bool) -> str:
        retry_instruction = ""
        if retry:
            retry_instruction = "\n上一次本部分返回未通过校验。请重新生成本部分，不要使用占位内容。"
        return (
            f"{prompt}\n\n本次仅生成 {section} 部分。"
            f"返回格式示例：{example}{retry_instruction}"
        )

    def _generate_and_parse(self, prompt: str) -> OptimizationResult:
        return self._parse_result(self._generate_content(prompt))

    def _generate_content(
        self,
        prompt: str,
        *,
        schema: dict[str, Any] = OPTIMIZATION_SCHEMA,
        schema_name: str = "optimized_transcript",
        system_prompt: str = SYSTEM_PROMPT,
        force_chat: bool = False,
    ) -> str:
        if force_chat:
            response = self._post(
                f"{self._base_url}/chat/completions",
                {
                    "model": self._config.model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt},
                    ],
                    "response_format": {"type": "json_object"},
                },
            )
            self._ensure_success(response)
            return self._chat_content(response)
        response = self._post(
            f"{self._base_url}/responses",
            {
                "model": self._config.model,
                "input": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": schema_name,
                        "schema": schema,
                    }
                },
                "max_output_tokens": 8192,
            },
        )
        if should_fallback(response.status_code):
            return self._generate_content(
                prompt,
                schema=schema,
                schema_name=schema_name,
                system_prompt=system_prompt,
                force_chat=True,
            )
        self._ensure_success(response)
        return self._responses_content(response)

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
        status = payload.get("status")
        if status == "failed":
            raise OptimizationError("文稿优化服务处理失败")
        if status == "incomplete":
            raise InvalidOptimizationResponse("文稿优化服务未完成请求")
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
    def _parse_json_object(content: str) -> dict[str, Any]:
        stripped = content.strip()
        if stripped.startswith("```") and stripped.endswith("```"):
            first_line, separator, remainder = stripped.partition("\n")
            if separator and first_line.casefold() in {"```", "```json"}:
                stripped = remainder[:-3].strip()
        try:
            payload = json.loads(stripped)
            if not isinstance(payload, dict):
                raise TypeError
            return payload
        except (json.JSONDecodeError, TypeError, ValueError):
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果") from None

    @classmethod
    def _parse_summary(cls, content: str) -> str:
        payload = cls._parse_json_object(content)
        if set(payload) != {"summary"}:
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果")
        return cls._require_section_text(payload["summary"])

    @classmethod
    def _parse_chapters(cls, content: str) -> tuple[OptimizationChapter, ...]:
        payload = cls._parse_json_object(content)
        if set(payload) != {"chapters"}:
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果")
        return cls._parse_chapter_list(payload["chapters"])

    @classmethod
    def _parse_article(cls, content: str) -> str:
        payload = cls._parse_json_object(content)
        if set(payload) != {"article"}:
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果")
        return cls._require_section_text(payload["article"])

    @staticmethod
    def _require_section_text(value: object) -> str:
        if not isinstance(value, str) or not value.strip() or _is_placeholder_text(value):
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果")
        return value

    @staticmethod
    def _parse_chapter_list(raw_chapters: object) -> tuple[OptimizationChapter, ...]:
        if not isinstance(raw_chapters, list) or not raw_chapters:
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果")
        chapters: list[OptimizationChapter] = []
        for item in raw_chapters:
            if not isinstance(item, dict) or set(item) != {
                "start_ms",
                "end_ms",
                "title",
                "description",
            }:
                raise InvalidOptimizationResponse("文稿优化服务返回了无效结果")
            start_ms = item["start_ms"]
            end_ms = item["end_ms"]
            title = item["title"]
            description = item["description"]
            if (
                type(start_ms) is not int
                or type(end_ms) is not int
                or start_ms < 0
                or start_ms >= end_ms
                or not isinstance(title, str)
                or not title.strip()
                or _is_placeholder_text(title)
                or not isinstance(description, str)
                or not description.strip()
                or _is_placeholder_text(description)
            ):
                raise InvalidOptimizationResponse("文稿优化服务返回了无效结果")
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
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果")
        return tuple(chapters)

    @classmethod
    def _parse_result(cls, content: str) -> OptimizationResult:
        payload = cls._parse_json_object(content)
        try:
            if set(payload) != {"summary", "chapters", "article"}:
                raise ValueError
            result = OptimizationResult(
                summary=payload["summary"],
                chapters=cls._parse_chapter_list(payload["chapters"]),
                article=payload["article"],
            )
            validate_optimization(result)
            return result
        except (TypeError, ValueError, InvalidOptimizationResponse):
            raise InvalidOptimizationResponse("文稿优化服务返回了无效结果") from None


def _is_placeholder_text(value: str) -> bool:
    meaningful = "".join(
        character
        for character in value.strip()
        if not unicodedata.category(character).startswith(("P", "S", "Z"))
    ).casefold()
    return not meaningful or meaningful in _PLACEHOLDER_TEXT

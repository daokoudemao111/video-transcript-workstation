from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.platforms.bilibili import (
    AuthenticatedBilibiliSubtitleResolver,
    BilibiliAdapter,
)
from app.platforms.errors import ResolverFailure
from app.platforms.runtime import YtDlpMetadataResolver


class CookieRecordingRunner:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.cookie_content = ""
        self.cookie_path: Path | None = None

    def run(
        self,
        arguments: Sequence[str],
        **_kwargs: object,
    ) -> object:
        cookie_index = list(arguments).index("--cookies")
        self.cookie_path = Path(arguments[cookie_index + 1])
        self.cookie_content = self.cookie_path.read_text(encoding="utf-8")
        if self.error is not None:
            raise self.error
        return type("Result", (), {"stdout": '{"id":"1","title":"video"}'})()


def make_resolver(
    tmp_path: Path, runner: CookieRecordingRunner
) -> YtDlpMetadataResolver:
    executable = tmp_path / ".venv" / "Scripts" / "yt-dlp.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"fixture")
    return YtDlpMetadataResolver(
        executable,
        tmp_path / ".runtime",
        runner,
        cookie_provider=lambda _url: (
            {
                "name": "sessionid",
                "value": "private-value",
                "domain": ".douyin.com",
                "path": "/",
                "secure": True,
                "expires": 0,
            },
        ),
    )


def test_metadata_resolver_uses_and_removes_runtime_cookie_file(tmp_path: Path) -> None:
    runner = CookieRecordingRunner()
    resolver = make_resolver(tmp_path, runner)

    resolver.extract("https://www.douyin.com/video/7380000000000000000")

    assert "private-value" in runner.cookie_content
    assert runner.cookie_path is not None
    assert runner.cookie_path.parent == tmp_path / ".runtime" / "temp"
    assert not runner.cookie_path.exists()


def test_fresh_cookie_error_is_classified_as_login_required(tmp_path: Path) -> None:
    from app.media.process import ProcessExecutionError

    runner = CookieRecordingRunner(
        error=ProcessExecutionError(
            "resolve", 1, "Fresh cookies (not necessarily logged in) are needed"
        )
    )
    resolver = make_resolver(
        tmp_path,
        runner,
    )

    with pytest.raises(ResolverFailure) as captured:
        resolver.extract("https://www.douyin.com/video/7380000000000000000")

    assert captured.value.code == "login_required"
    assert "private-value" not in str(captured.value)
    assert runner.cookie_path is not None
    assert not runner.cookie_path.exists()


class EmptySubtitleResolver:
    def extract(self, _url: str, **_kwargs: Any) -> Mapping[str, Any]:
        return {
            "id": "BV1xx411c7mD",
            "title": "有登录字幕的视频",
            "subtitles": {},
        }


class JsonSubtitleFetcher:
    def fetch(self, url: str) -> str:
        assert url == "https://aisubtitle.hdslb.com/subtitle.json"
        return json.dumps(
            {"body": [{"from": 0.4, "to": 1.8, "content": "登录后字幕"}]}
        )


def test_bilibili_uses_authenticated_player_subtitle_fallback() -> None:
    requested: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requested.append(request)
        if request.url.path == "/x/web-interface/view":
            payload = {"code": 0, "data": {"aid": 123, "cid": 456}}
        else:
            payload = {
                "code": 0,
                "data": {
                    "subtitle": {
                        "subtitles": [
                            {
                                "lan": "ai-zh",
                                "lan_doc": "中文（自动生成）",
                                "subtitle_url": "//aisubtitle.hdslb.com/subtitle.json",
                            }
                        ]
                    }
                },
            }
        return httpx.Response(200, json=payload, request=request)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        fallback = AuthenticatedBilibiliSubtitleResolver(
            cookie_provider=lambda: ({"name": "SESSDATA", "value": "secret"},),
            client=client,
        )
        adapter = BilibiliAdapter(
            EmptySubtitleResolver(),
            JsonSubtitleFetcher(),
            subtitle_resolver=fallback,
        )
        video = adapter.resolve_video("https://www.bilibili.com/video/BV1xx411c7mD")
        document = adapter.fetch_subtitles(video)

    assert document is not None
    assert document.language == "ai-zh"
    assert document.source_kind == "platform_ai"
    assert document.segments[0].text == "登录后字幕"
    assert len(requested) == 2
    assert all("SESSDATA=secret" in request.headers.get("cookie", "") for request in requested)

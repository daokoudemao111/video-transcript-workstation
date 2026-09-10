from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Self

import httpx
import pytest
from app.media.process import (
    ProcessCancelledError,
    ProcessExecutionError,
    ProcessResult,
    ProcessTimeoutError,
)
from app.platforms.errors import (
    PlatformResponseError,
    ResolverFailure,
    UnsafeRedirectError,
)
from app.platforms.runtime import (
    HttpxPublicTextTransport,
    PublicSubtitleFetcher,
    PublicTextResponse,
    YtDlpMetadataResolver,
    fetch_public_text,
)
from app.platforms.security import PublicUrl


def public_dns(_host: str) -> Iterable[str]:
    return ["8.8.8.8"]


def test_download_snapshot_reuses_metadata_and_cookie_snapshot(tmp_path: Path) -> None:
    runner = RecordingRunner()
    resolver = make_resolver(tmp_path, runner)
    resolver._cookie_provider = lambda _url: ({'name': 'sessionid', 'value': 'original'},)
    url = 'https://www.douyin.com/video/7679827228313537802'
    resolver.extract(url)
    runner.error = AssertionError('must not extract twice')
    resolver._cookie_provider = lambda _url: ({'name': 'sessionid', 'value': 'changed'},)
    snapshot = resolver.download_snapshot(url)
    assert snapshot.payload['id'] == 'BV1'
    assert snapshot.cookies[0]['value'] == 'original'
    with pytest.raises(ResolverFailure):
        resolver.download_snapshot(url, refresh=True)


def test_snapshot_expires_and_returned_payload_is_independent(tmp_path: Path, monkeypatch) -> None:
    now = [10.0]
    monkeypatch.setattr('app.platforms.runtime.time.monotonic', lambda: now[0])
    runner = RecordingRunner()
    resolver = make_resolver(tmp_path, runner)
    url = 'https://www.douyin.com/video/12345678'
    first = resolver.download_snapshot(url)
    first.payload['title'] = 'mutated'
    assert resolver.download_snapshot(url).payload['title'] == '标题'
    now[0] += 60
    runner.stdout = '{"id":"new","title":"new"}'
    assert resolver.download_snapshot(url).payload['id'] == 'new'


def test_snapshot_is_not_shared_across_threads(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor
    runner = RecordingRunner()
    resolver = make_resolver(tmp_path, runner)
    url = 'https://www.douyin.com/video/12345678'
    resolver.extract(url)
    runner.stdout = '{"id":"other","title":"other"}'
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(resolver.download_snapshot, url).result().payload['id'] == 'other'
    assert resolver.download_snapshot(url).payload['id'] == 'BV1'


@pytest.mark.parametrize('stderr,code', [
    ('HTTP Error 403: Forbidden; Fresh cookies (not necessarily logged in) are needed', 'session_refresh'),
    ('HTTP Error 403: Forbidden', 'access_denied'),
    ('Fresh cookies are needed', 'session_refresh'),
    ('HTTP Error 403: CAPTCHA verification', 'verification_required'),
])
def test_cookie_hints_do_not_falsely_report_logged_out(tmp_path: Path, stderr: str, code: str) -> None:
    resolver = make_resolver(tmp_path, RecordingRunner(error=ProcessExecutionError('metadata', 1, stderr)))
    with pytest.raises(ResolverFailure) as captured:
        resolver.extract('https://www.douyin.com/video/7679827228313537802')
    assert captured.value.code == code


class RecordingRunner:
    def __init__(
        self,
        *,
        stdout: str = '{"id":"BV1","title":"标题"}',
        error: Exception | None = None,
    ) -> None:
        self.stdout = stdout
        self.error = error
        self.arguments: list[str] = []
        self.sensitive_values: Sequence[str] = ()
        self.cancel_requested: object = None
        self.timeout_seconds: float | None = None

    def run(
        self,
        arguments: Sequence[str],
        *,
        stage: str,
        cancel_requested: object = None,
        sensitive_values: Sequence[str] = (),
        cwd: Path | None = None,
        timeout_seconds: float | None = None,
    ) -> ProcessResult:
        del stage, cwd
        self.arguments = list(arguments)
        self.sensitive_values = sensitive_values
        self.cancel_requested = cancel_requested
        self.timeout_seconds = timeout_seconds
        if self.error is not None:
            raise self.error
        return ProcessResult(self.stdout, "", 0)


def make_resolver(tmp_path: Path, runner: RecordingRunner) -> YtDlpMetadataResolver:
    executable = tmp_path / ".venv" / "Scripts" / "yt-dlp.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"fixture")
    runtime_root = tmp_path / ".runtime"
    return YtDlpMetadataResolver(executable, runtime_root, runner)


def test_metadata_resolver_uses_json_without_downloading(tmp_path: Path) -> None:
    runner = RecordingRunner()
    resolver = make_resolver(tmp_path, runner)
    url = "https://www.bilibili.com/video/BV1xx411c7mD"

    payload = resolver.extract(url)

    assert payload["id"] == "BV1"
    assert runner.arguments[8:11] == [
        "--skip-download",
        "--no-playlist",
        "--dump-single-json",
    ]
    assert "--cache-dir" in runner.arguments
    assert "--output" not in runner.arguments
    assert runner.sensitive_values == [url]


def test_metadata_resolver_forwards_cancellation_callback(tmp_path: Path) -> None:
    runner = RecordingRunner()
    resolver = make_resolver(tmp_path, runner)
    cancel_requested = lambda: True

    resolver.extract(
        "https://www.bilibili.com/video/BV1xx411c7mD",
        cancel_requested=cancel_requested,
    )

    assert runner.cancel_requested is cancel_requested


def test_metadata_resolver_uses_bounded_network_retries_and_deadline(
    tmp_path: Path,
) -> None:
    runner = RecordingRunner()
    resolver = make_resolver(tmp_path, runner)

    resolver.extract("https://www.bilibili.com/video/BV1xx411c7mD")

    assert runner.timeout_seconds == 90.0
    assert runner.arguments[1:8] == [
        "--no-config",
        "--socket-timeout",
        "15",
        "--retries",
        "2",
        "--extractor-retries",
        "2",
    ]


def test_metadata_resolver_classifies_process_timeout(tmp_path: Path) -> None:
    resolver = make_resolver(
        tmp_path,
        RecordingRunner(error=ProcessTimeoutError("resolve metadata", 90.0)),
    )

    with pytest.raises(ResolverFailure) as captured:
        resolver.extract("https://www.bilibili.com/video/BV1xx411c7mD")

    assert captured.value.code == "timeout"
    assert "BV1xx411c7mD" not in str(captured.value)


def test_metadata_resolver_rejects_malformed_json(tmp_path: Path) -> None:
    resolver = make_resolver(tmp_path, RecordingRunner(stdout="not-json"))

    with pytest.raises(ResolverFailure) as captured:
        resolver.extract("https://www.bilibili.com/video/BV1xx411c7mD")

    assert captured.value.code == "response"


def test_metadata_resolver_preserves_process_cancellation(tmp_path: Path) -> None:
    resolver = make_resolver(
        tmp_path,
        RecordingRunner(error=ProcessCancelledError("metadata cancelled")),
    )

    with pytest.raises(ProcessCancelledError, match="metadata cancelled"):
        resolver.extract("https://www.bilibili.com/video/BV1xx411c7mD")


@pytest.mark.parametrize(
    ("stderr", "code"),
    [
        ("Sign in to confirm you are not a bot", "login_required"),
        ("Please complete CAPTCHA verification", "verification_required"),
        ("HTTP Error 429: Too Many Requests", "rate_limited"),
        ("HTTP Error 404: video unavailable", "not_found"),
        ("HTTP Error 403: private video", "not_found"),
        ("unexpected resolver crash cookie=secret", "response"),
    ],
)
def test_metadata_resolver_classifies_bounded_failures(
    tmp_path: Path, stderr: str, code: str
) -> None:
    error = ProcessExecutionError("resolve", 1, stderr)
    resolver = make_resolver(tmp_path, RecordingRunner(error=error))

    with pytest.raises(ResolverFailure) as captured:
        resolver.extract("https://www.douyin.com/video/7380000000000000000")

    assert captured.value.code == code
    assert "secret" not in str(captured.value)


class RecordingTextTransport:
    def __init__(self, responses: dict[str, PublicTextResponse]) -> None:
        self.responses = responses
        self.requested: list[str] = []
        self.max_bytes: list[int] = []

    def get(self, target: PublicUrl, *, max_bytes: int) -> PublicTextResponse:
        self.requested.append(target.url)
        self.max_bytes.append(max_bytes)
        return self.responses[target.url]


def test_public_text_fetch_revalidates_redirects_and_decodes_utf8() -> None:
    transport = RecordingTextTransport(
        {
            "https://sub.example.test/one": PublicTextResponse(
                302, "https://cdn.example.test/two", b"", None
            ),
            "https://cdn.example.test/two": PublicTextResponse(
                200, None, "中文字幕".encode(), "utf-8"
            ),
        }
    )

    content = fetch_public_text(
        "https://sub.example.test/one",
        transport,
        resolve_host=public_dns,
        max_redirects=3,
        max_bytes=5 * 1024 * 1024,
    )

    assert content == "中文字幕"
    assert transport.requested == [
        "https://sub.example.test/one",
        "https://cdn.example.test/two",
    ]


def test_public_text_fetch_allows_proxy_fake_ip_for_trusted_subtitle_domain() -> None:
    url = "https://aisubtitle.hdslb.com/subtitle.json"
    transport = RecordingTextTransport(
        {url: PublicTextResponse(200, None, "中文字幕".encode(), "utf-8")}
    )

    content = fetch_public_text(
        url,
        transport,
        resolve_host=lambda _host: ["198.18.0.195"],
        trusted_fake_ip_domains=("hdslb.com",),
    )

    assert content == "中文字幕"
    assert transport.requested == [url]


def test_public_text_fetch_rejects_proxy_fake_ip_for_untrusted_domain() -> None:
    with pytest.raises(UnsafeRedirectError):
        fetch_public_text(
            "https://attacker.example/subtitle.json",
            RecordingTextTransport({}),
            resolve_host=lambda _host: ["198.18.0.195"],
            trusted_fake_ip_domains=("hdslb.com",),
        )


def test_public_text_fetch_rejects_real_private_ip_for_trusted_domain() -> None:
    with pytest.raises(UnsafeRedirectError):
        fetch_public_text(
            "https://aisubtitle.hdslb.com/subtitle.json",
            RecordingTextTransport({}),
            resolve_host=lambda _host: ["192.168.1.10"],
            trusted_fake_ip_domains=("hdslb.com",),
        )


def test_public_text_fetch_rejects_private_redirect_before_request() -> None:
    transport = RecordingTextTransport(
        {
            "https://sub.example.test/one": PublicTextResponse(
                302, "http://127.0.0.1/private", b"", None
            )
        }
    )

    with pytest.raises(UnsafeRedirectError):
        fetch_public_text(
            "https://sub.example.test/one",
            transport,
            resolve_host=public_dns,
        )

    assert transport.requested == ["https://sub.example.test/one"]


def test_public_text_fetch_rejects_more_than_three_redirects() -> None:
    transport = RecordingTextTransport(
        {
            "https://a.example.test/1": PublicTextResponse(
                302, "https://b.example.test/2", b"", None
            ),
            "https://b.example.test/2": PublicTextResponse(
                302, "https://c.example.test/3", b"", None
            ),
            "https://c.example.test/3": PublicTextResponse(
                302, "https://d.example.test/4", b"", None
            ),
            "https://d.example.test/4": PublicTextResponse(
                302, "https://e.example.test/5", b"", None
            ),
        }
    )

    with pytest.raises(UnsafeRedirectError, match="3"):
        fetch_public_text(
            "https://a.example.test/1",
            transport,
            resolve_host=public_dns,
            max_redirects=3,
        )

    assert "https://e.example.test/5" not in transport.requested


def test_public_text_fetch_rejects_response_larger_than_limit() -> None:
    transport = RecordingTextTransport(
        {
            "https://sub.example.test/large": PublicTextResponse(
                200, None, b"12345", "utf-8"
            )
        }
    )

    with pytest.raises(PlatformResponseError, match="过大"):
        fetch_public_text(
            "https://sub.example.test/large",
            transport,
            resolve_host=public_dns,
            max_bytes=4,
        )


def test_httpx_text_transport_pins_address_and_limits_body() -> None:
    requested: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requested.append(request)
        return httpx.Response(200, content="字幕".encode(), request=request)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        response = HttpxPublicTextTransport(client).get(
            PublicUrl(
                url="https://sub.example.test/file.vtt",
                hostname="sub.example.test",
                addresses=("8.8.8.8",),
            ),
            max_bytes=1024,
        )

    assert str(requested[0].url) == "https://8.8.8.8/file.vtt"
    assert requested[0].headers["host"] == "sub.example.test"
    assert requested[0].extensions["sni_hostname"] == "sub.example.test"
    assert response.content == "字幕".encode()


def test_default_subtitle_client_uses_safe_http_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, object] = {}

    class RecordingClient:
        def __init__(self, **kwargs: object) -> None:
            observed.update(kwargs)

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(httpx, "Client", RecordingClient)
    monkeypatch.setattr(
        "app.platforms.runtime.fetch_public_text",
        lambda *_args, **_kwargs: "字幕",
    )

    assert PublicSubtitleFetcher().fetch("https://sub.example.test/file.vtt") == "字幕"
    assert observed["follow_redirects"] is False
    assert observed["timeout"] == 5.0
    assert observed["trust_env"] is False


def test_default_subtitle_fetcher_limits_fake_ip_compatibility_to_bilibili(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, object] = {}

    class RecordingClient:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    def record_fetch(*_args: object, **kwargs: object) -> str:
        observed.update(kwargs)
        return "字幕"

    monkeypatch.setattr(httpx, "Client", RecordingClient)
    monkeypatch.setattr("app.platforms.runtime.fetch_public_text", record_fetch)

    assert PublicSubtitleFetcher().fetch("https://aisubtitle.hdslb.com/file.json") == "字幕"
    assert observed["trusted_fake_ip_domains"] == ("hdslb.com",)

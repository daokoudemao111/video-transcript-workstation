from collections.abc import Iterable
from typing import Any

import httpx
import pytest
from app.platforms.bilibili import BilibiliAdapter
from app.platforms.douyin import DouyinAdapter
from app.platforms.errors import PlatformResponseError, UnsafeRedirectError
from app.platforms.security import (
    HttpxRedirectTransport,
    PublicUrl,
    RedirectResponse,
    resolve_short_url,
    validate_public_url,
)


def public_dns(_host: str) -> Iterable[str]:
    return ["8.8.8.8"]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/video",
        "http://[::1]/video",
        "http://192.168.1.10/video",
        "http://169.254.1.1/video",
        "http://localhost/video",
        "http://user:password@example.com/video",
    ],
)
def test_private_local_or_credentialed_targets_are_rejected(url: str) -> None:
    with pytest.raises(UnsafeRedirectError):
        validate_public_url(url, public_dns)


def test_hostname_resolving_to_private_ip_is_rejected() -> None:
    with pytest.raises(UnsafeRedirectError, match="private"):
        validate_public_url("https://redirect.example.test/video", lambda _host: ["10.0.0.5"])


class FakeRedirectTransport:
    def __init__(self, locations: dict[str, str | None]) -> None:
        self.locations = locations
        self.requested: list[str] = []

    def head(self, target: PublicUrl) -> RedirectResponse:
        self.requested.append(target.url)
        location = self.locations[target.url]
        return RedirectResponse(302 if location else 200, location)


def test_httpx_redirect_transport_uses_head_without_following_redirects() -> None:
    requested: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requested.append(request)
        return httpx.Response(
            302,
            headers={"Location": "https://www.douyin.com/video/7673309251879701766"},
            request=request,
        )

    with httpx.Client(
        transport=httpx.MockTransport(respond), follow_redirects=False
    ) as client:
        response = HttpxRedirectTransport(client).head(
            PublicUrl(
                url="https://v.douyin.com/example",
                hostname="v.douyin.com",
                addresses=("8.8.8.8",),
            )
        )

    assert [(item.method, str(item.url)) for item in requested] == [
        ("HEAD", "https://8.8.8.8/example")
    ]
    assert requested[0].headers["host"] == "v.douyin.com"
    assert requested[0].extensions["sni_hostname"] == "v.douyin.com"
    assert response == RedirectResponse(
        302, "https://www.douyin.com/video/7673309251879701766"
    )


def test_httpx_redirect_transport_reports_network_failure_in_chinese() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)

    with (
        httpx.Client(transport=httpx.MockTransport(fail)) as client,
        pytest.raises(PlatformResponseError, match="短链接访问失败"),
    ):
        HttpxRedirectTransport(client).head(
            PublicUrl(
                url="https://v.douyin.com/example",
                hostname="v.douyin.com",
                addresses=("8.8.8.8",),
            )
        )


def test_public_short_url_client_ignores_environment_proxies(monkeypatch: pytest.MonkeyPatch) -> None:
    observed: dict[str, object] = {}

    class RecordingClient:
        def __init__(self, **kwargs: object) -> None:
            observed.update(kwargs)

        def __enter__(self) -> Any:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(httpx, "Client", RecordingClient)
    monkeypatch.setattr(
        "app.platforms.security.resolve_short_url",
        lambda url, _transport: url,
    )

    from app.platforms.security import resolve_public_short_url

    resolve_public_short_url("https://v.douyin.com/example")

    assert observed["trust_env"] is False
    assert observed["limits"] == httpx.Limits(max_keepalive_connections=0)


def test_short_url_resolves_with_at_most_three_public_redirects() -> None:
    transport = FakeRedirectTransport(
        {
            "https://b23.tv/one": "https://redirect.example.test/two",
            "https://redirect.example.test/two": "https://www.bilibili.com/video/BV1xx411c7mD",
            "https://www.bilibili.com/video/BV1xx411c7mD": None,
        }
    )

    assert resolve_short_url(
        "https://b23.tv/one", transport, resolve_host=public_dns
    ) == "https://www.bilibili.com/video/BV1xx411c7mD"
    assert len(transport.requested) == 3


def test_short_url_rejects_more_than_three_redirects() -> None:
    transport = FakeRedirectTransport(
        {
            "https://v.douyin.com/one": "https://a.example.test/two",
            "https://a.example.test/two": "https://b.example.test/three",
            "https://b.example.test/three": "https://c.example.test/four",
            "https://c.example.test/four": "https://d.example.test/five",
        }
    )

    with pytest.raises(UnsafeRedirectError, match="3"):
        resolve_short_url(
            "https://v.douyin.com/one", transport, resolve_host=public_dns
        )
    assert "https://d.example.test/five" not in transport.requested


def test_redirect_to_private_target_is_rejected_before_request() -> None:
    transport = FakeRedirectTransport(
        {"https://b23.tv/one": "http://192.168.0.2/internal"}
    )

    with pytest.raises(UnsafeRedirectError):
        resolve_short_url(
            "https://b23.tv/one", transport, resolve_host=public_dns
        )
    assert transport.requested == ["https://b23.tv/one"]


class RecordingMetadataResolver:
    def __init__(self, video_id: str) -> None:
        self.video_id = video_id
        self.urls: list[str] = []

    def extract(self, url: str, **_kwargs: Any) -> dict[str, Any]:
        self.urls.append(url)
        return {"id": self.video_id, "title": "sample", "webpage_url": url}


@pytest.mark.parametrize(
    ("adapter_type", "short_url", "long_url", "video_id"),
    [
        (
            BilibiliAdapter,
            "https://b23.tv/one",
            "https://www.bilibili.com/video/BV1xx411c7mD",
            "BV1xx411c7mD",
        ),
        (
            DouyinAdapter,
            "https://v.douyin.com/one",
            "https://www.douyin.com/video/7380000000000000000",
            "7380000000000000000",
        ),
    ],
)
def test_adapter_resolves_short_link_before_metadata_parser(
    adapter_type: type[BilibiliAdapter] | type[DouyinAdapter],
    short_url: str,
    long_url: str,
    video_id: str,
) -> None:
    resolver = RecordingMetadataResolver(video_id)
    adapter = adapter_type(resolver, short_link_resolver=lambda _url: long_url)

    assert adapter.resolve_video(short_url).video_id == video_id
    assert resolver.urls == [long_url]


def test_adapter_never_passes_unresolved_short_link_to_metadata_parser() -> None:
    resolver = RecordingMetadataResolver("BV1xx411c7mD")
    adapter = BilibiliAdapter(resolver)

    with pytest.raises(PlatformResponseError, match="safe short-link"):
        adapter.resolve_video("https://b23.tv/one")
    assert resolver.urls == []

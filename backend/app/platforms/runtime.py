from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from threading import local
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from app.media.process import ProcessCancelledError, ProcessTimeoutError
from app.platforms.cookies import sensitive_cookie_values, temporary_cookie_file
from app.platforms.errors import (
    PlatformResponseError,
    ResolverFailure,
    UnsafeRedirectError,
)
from app.platforms.security import HostResolver, PublicUrl, resolve_public_url


class ProcessOutput(Protocol):
    stdout: str


@dataclass(frozen=True)
class DownloadSnapshot:
    payload: Mapping[str, Any]
    cookies: tuple[Mapping[str, Any], ...]


class MetadataProcessRunner(Protocol):
    def run(
        self,
        arguments: Sequence[str],
        *,
        stage: str,
        cancel_requested: Callable[[], bool] | None = None,
        sensitive_values: Sequence[str] = (),
        timeout_seconds: float | None = None,
    ) -> ProcessOutput: ...


class YtDlpMetadataResolver:
    def __init__(
        self,
        executable: Path,
        runtime_root: Path,
        runner: MetadataProcessRunner,
        cookie_provider: Callable[[str], Sequence[Mapping[str, Any]]] | None = None,
    ) -> None:
        self._executable = executable.resolve()
        if not self._executable.is_file():
            raise ValueError(f"yt-dlp executable does not exist: {self._executable}")
        self._runtime_root = runtime_root.resolve()
        self._runner = runner
        self._cookie_provider = cookie_provider
        self._snapshot_state = local()

    def download_snapshot(
        self, url: str, *, refresh: bool = False,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> DownloadSnapshot:
        if cancel_requested and cancel_requested():
            raise ProcessCancelledError('metadata cancelled')
        cached = getattr(self._snapshot_state, 'value', None)
        if refresh or cached is None or cached[0] != url or time.monotonic() - cached[1] >= 60:
            self.extract(url, cancel_requested=cancel_requested)
            cached = self._snapshot_state.value
        return deepcopy(cached[2])

    def extract(
        self,
        url: str,
        *,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> Mapping[str, Any]:
        self._snapshot_state.value = None
        try:
            cookies = tuple(self._cookie_provider(url)) if self._cookie_provider else ()
            with temporary_cookie_file(self._runtime_root, cookies) as cookie_file:
                arguments = [
                    str(self._executable),
                    "--no-config",
                    "--socket-timeout",
                    "15",
                    "--retries",
                    "2",
                    "--extractor-retries",
                    "2",
                    "--skip-download",
                    "--no-playlist",
                    "--dump-single-json",
                    "--cache-dir",
                    str(self._runtime_root / "cache" / "yt-dlp"),
                ]
                if cookie_file is not None:
                    arguments.extend(["--cookies", str(cookie_file)])
                arguments.append(url)
                sensitive_values = [url, *sensitive_cookie_values(cookies)]
                result = self._runner.run(
                    arguments,
                    stage="resolve platform metadata",
                    cancel_requested=cancel_requested,
                    sensitive_values=sensitive_values,
                    timeout_seconds=90.0,
                )
            payload = json.loads(result.stdout)
        except ProcessTimeoutError:
            raise ResolverFailure("timeout", "metadata resolution timed out") from None
        except (ProcessCancelledError, ResolverFailure, UnsafeRedirectError):
            raise
        except json.JSONDecodeError:
            raise ResolverFailure(
                "response", "yt-dlp returned invalid JSON"
            ) from None
        except Exception as error:  # noqa: BLE001 - external process boundary
            stderr = str(getattr(error, "stderr", ""))
            raise _classify_resolver_error(stderr) from None
        if not isinstance(payload, Mapping):
            raise ResolverFailure("response", "yt-dlp JSON root is not an object")
        self._snapshot_state.value = (
            url, time.monotonic(), DownloadSnapshot(deepcopy(payload), deepcopy(cookies)),
        )
        return payload

def _classify_resolver_error(stderr: str) -> ResolverFailure:
    lowered = stderr.lower()
    if any(value in lowered for value in ("captcha", "verification")):
        return ResolverFailure("verification_required", "manual verification required")
    if 'private video' in lowered:
        return ResolverFailure('not_found', 'video is private')
    if any(
        value in lowered
        for value in ("sign in", "login required", "log in to", "login is required")
    ):
        return ResolverFailure("login_required", "login required")
    if "429" in lowered or "too many requests" in lowered:
        return ResolverFailure("rate_limited", "platform rate limited the request")
    if "404" in lowered or "unavailable" in lowered or "not found" in lowered:
        return ResolverFailure("not_found", "video was not found")
    if any(value in lowered for value in ("403", "access denied")):
        return ResolverFailure("access_denied", "platform denied access")
    if 'fresh cookies' in lowered or 'cookies are needed' in lowered:
        return ResolverFailure('session_refresh', 'platform session needs refresh')
    if any(value in lowered for value in ('timed out', 'timeout', 'connection reset', '502', '503')):
        return ResolverFailure('timeout', 'platform connection failed')
    return ResolverFailure("response", "platform metadata resolution failed")


@dataclass(frozen=True, slots=True)
class PublicTextResponse:
    status_code: int
    location: str | None
    content: bytes
    encoding: str | None


class PublicTextTransport(Protocol):
    def get(self, target: PublicUrl, *, max_bytes: int) -> PublicTextResponse: ...


class HttpxPublicTextTransport:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def get(self, target: PublicUrl, *, max_bytes: int) -> PublicTextResponse:
        parsed = urlsplit(target.url)
        host_header = _format_authority(target.hostname, parsed.port)
        last_error: httpx.HTTPError | None = None
        for address in target.addresses:
            pinned_url = urlunsplit(
                (
                    parsed.scheme,
                    _format_authority(address, parsed.port),
                    parsed.path,
                    parsed.query,
                    "",
                )
            )
            try:
                with self._client.stream(
                    "GET",
                    pinned_url,
                    headers={"Host": host_header},
                    extensions={"sni_hostname": target.hostname},
                ) as response:
                    content_length = response.headers.get("content-length")
                    if content_length is not None:
                        try:
                            if int(content_length) > max_bytes:
                                raise PlatformResponseError("平台字幕响应过大，已停止读取")
                        except ValueError:
                            pass
                    content = bytearray()
                    if response.status_code not in _REDIRECT_CODES:
                        for chunk in response.iter_bytes():
                            content.extend(chunk)
                            if len(content) > max_bytes:
                                raise PlatformResponseError(
                                    "平台字幕响应过大，已停止读取"
                                )
                    return PublicTextResponse(
                        response.status_code,
                        response.headers.get("location"),
                        bytes(content),
                        response.encoding,
                    )
            except httpx.HTTPError as error:
                last_error = error
                continue
        raise PlatformResponseError("平台字幕下载失败，请检查网络后重试") from last_error


_REDIRECT_CODES = {301, 302, 303, 307, 308}


def fetch_public_text(
    url: str,
    transport: PublicTextTransport,
    *,
    resolve_host: HostResolver | None = None,
    trusted_fake_ip_domains: Sequence[str] = (),
    max_redirects: int = 3,
    max_bytes: int = 5 * 1024 * 1024,
) -> str:
    if max_redirects < 0 or max_bytes < 1:
        raise ValueError("public text limits must be positive")
    current = resolve_public_url(
        url,
        resolve_host=resolve_host,
        trusted_fake_ip_domains=trusted_fake_ip_domains,
    )
    redirects = 0
    while True:
        response = transport.get(current, max_bytes=max_bytes)
        if response.status_code in _REDIRECT_CODES:
            if not response.location:
                raise UnsafeRedirectError("Subtitle redirect is missing Location")
            if redirects >= max_redirects:
                raise UnsafeRedirectError(
                    f"Subtitle URL exceeded {max_redirects} redirects"
                )
            current = resolve_public_url(
                urljoin(current.url, response.location),
                resolve_host=resolve_host,
                trusted_fake_ip_domains=trusted_fake_ip_domains,
            )
            redirects += 1
            continue
        if not 200 <= response.status_code < 300:
            raise PlatformResponseError(
                f"平台字幕下载失败，HTTP 状态 {response.status_code}"
            )
        if len(response.content) > max_bytes:
            raise PlatformResponseError("平台字幕响应过大，已停止读取")
        encoding = response.encoding or "utf-8"
        try:
            return response.content.decode(encoding, errors="replace")
        except LookupError:
            return response.content.decode("utf-8", errors="replace")


class PublicSubtitleFetcher:
    def __init__(
        self,
        *,
        transport: PublicTextTransport | None = None,
        resolve_host: HostResolver | None = None,
        trusted_fake_ip_domains: Sequence[str] = ("hdslb.com",),
    ) -> None:
        self._transport = transport
        self._resolve_host = resolve_host
        self._trusted_fake_ip_domains = tuple(trusted_fake_ip_domains)

    def fetch(self, url: str) -> str:
        if self._transport is not None:
            return fetch_public_text(
                url,
                self._transport,
                resolve_host=self._resolve_host,
                trusted_fake_ip_domains=self._trusted_fake_ip_domains,
            )
        with httpx.Client(
            follow_redirects=False,
            timeout=5.0,
            trust_env=False,
            limits=httpx.Limits(max_keepalive_connections=0),
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 Chrome/127.0.0.0 Safari/537.36"
                )
            },
        ) as client:
            return fetch_public_text(
                url,
                HttpxPublicTextTransport(client),
                resolve_host=self._resolve_host,
                trusted_fake_ip_domains=self._trusted_fake_ip_domains,
            )


def _format_authority(host: str, port: int | None) -> str:
    formatted_host = f"[{host}]" if ":" in host else host
    return formatted_host if port is None else f"{formatted_host}:{port}"

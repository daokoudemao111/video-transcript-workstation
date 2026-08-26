from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from app.platforms.errors import PlatformResponseError, UnsafeRedirectError

HostResolver = Callable[[str], Iterable[str]]
_PROXY_FAKE_IP_NETWORK = ipaddress.ip_network("198.18.0.0/15")


@dataclass(frozen=True, slots=True)
class RedirectResponse:
    status_code: int
    location: str | None


@dataclass(frozen=True, slots=True)
class PublicUrl:
    url: str
    hostname: str
    addresses: tuple[str, ...]


class RedirectTransport(Protocol):
    def head(self, target: PublicUrl) -> RedirectResponse: ...


class HttpxRedirectTransport:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def head(self, target: PublicUrl) -> RedirectResponse:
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
                response = self._client.head(
                    pinned_url,
                    headers={"Host": host_header},
                    extensions={"sni_hostname": target.hostname},
                )
            except httpx.HTTPError as error:
                last_error = error
                continue
            return RedirectResponse(
                response.status_code, response.headers.get("location")
            )
        raise PlatformResponseError("短链接访问失败，请检查网络后重试") from last_error


def _format_authority(host: str, port: int | None) -> str:
    formatted_host = f"[{host}]" if ":" in host else host
    return formatted_host if port is None else f"{formatted_host}:{port}"


def _system_resolve(host: str) -> Iterable[str]:
    return {
        item[4][0]
        for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    }


def _resolve_public_url(
    url: str,
    resolve_host: HostResolver = _system_resolve,
    *,
    trusted_fake_ip_domains: Iterable[str] = (),
) -> PublicUrl:
    parsed = urlsplit(url.strip())
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise UnsafeRedirectError("Redirect target must be an HTTP(S) URL")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeRedirectError("Redirect target must not contain credentials")
    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith((".localhost", ".local")):
        raise UnsafeRedirectError("Redirect target must not be local")

    try:
        literal_address = ipaddress.ip_address(host)
        addresses = (literal_address,)
    except ValueError:
        try:
            addresses = tuple(ipaddress.ip_address(item) for item in resolve_host(host))
        except (OSError, ValueError) as error:
            raise UnsafeRedirectError("Redirect target DNS resolution failed") from error
        if not addresses:
            raise UnsafeRedirectError("Redirect target DNS returned no addresses")

    if any(
        not address.is_global
        and not _is_trusted_proxy_fake_ip(
            host, address, trusted_fake_ip_domains
        )
        for address in addresses
    ):
        raise UnsafeRedirectError("Redirect target resolved to a private or local address")
    return PublicUrl(
        url=url.strip(),
        hostname=host,
        addresses=tuple(str(address) for address in addresses),
    )


def validate_public_url(url: str, resolve_host: HostResolver = _system_resolve) -> str:
    return _resolve_public_url(url, resolve_host).url


def resolve_public_url(
    url: str,
    *,
    resolve_host: HostResolver | None = None,
    trusted_fake_ip_domains: Iterable[str] = (),
) -> PublicUrl:
    return _resolve_public_url(
        url,
        resolve_host or _system_resolve,
        trusted_fake_ip_domains=trusted_fake_ip_domains,
    )


def _is_trusted_proxy_fake_ip(
    host: str,
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
    trusted_domains: Iterable[str],
) -> bool:
    if address not in _PROXY_FAKE_IP_NETWORK:
        return False
    for raw_domain in trusted_domains:
        domain = raw_domain.strip().lower().strip(".")
        if domain and (host == domain or host.endswith(f".{domain}")):
            return True
    return False


def resolve_short_url(
    url: str,
    transport: RedirectTransport,
    *,
    resolve_host: HostResolver = _system_resolve,
    max_redirects: int = 3,
) -> str:
    if max_redirects < 0:
        raise ValueError("max_redirects cannot be negative")
    current = _resolve_public_url(url, resolve_host)
    redirects = 0
    while True:
        response = transport.head(current)
        if response.status_code not in {301, 302, 303, 307, 308}:
            return current.url
        if not response.location:
            raise UnsafeRedirectError("Redirect response is missing Location")
        if redirects >= max_redirects:
            raise UnsafeRedirectError(f"Short URL exceeded {max_redirects} redirects")
        current = _resolve_public_url(
            urljoin(current.url, response.location), resolve_host
        )
        redirects += 1


def resolve_public_short_url(url: str) -> str:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/127.0.0.0 Safari/537.36"
        )
    }
    with httpx.Client(
        follow_redirects=False,
        timeout=5.0,
        headers=headers,
        trust_env=False,
        limits=httpx.Limits(max_keepalive_connections=0),
    ) as client:
        return resolve_short_url(url, HttpxRedirectTransport(client))

"""Ephemeral, whitelisted yt-dlp information; never store it in task records."""
from __future__ import annotations

import json
import tempfile
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app.platforms.errors import ResolverFailure
from app.platforms.security import resolve_public_url

_FIELDS = ('format_id', 'ext', 'vcodec', 'acodec', 'width', 'height', 'fps',
           'tbr', 'abr', 'vbr', 'filesize', 'filesize_approx', 'quality', 'preference')


def _media_fields(
    source: Mapping[str, Any], *, trusted_fake_ip_domains: Collection[str] = (),
) -> dict[str, Any]:
    result = {key: source[key] for key in _FIELDS if key in source}
    url = source.get('url')
    if isinstance(url, str) and url:
        result['url'] = resolve_public_url(
            url, trusted_fake_ip_domains=trusted_fake_ip_domains,
        ).url
    headers = source.get('http_headers')
    if isinstance(headers, Mapping):
        result['http_headers'] = {
            key: value for key, value in headers.items()
            if isinstance(key, str)
            and key.lower() in ('user-agent', 'referer', 'origin', 'accept', 'accept-language')
            and isinstance(value, str) and '\r' not in value and '\n' not in value
        }
    return result


@contextmanager
def temporary_download_info(
    runtime_root: Path, payload: Mapping[str, Any], video_id: str,
    *, trusted_fake_ip_domains: Collection[str] = (),
) -> Iterator[Path | None]:
    if str(payload.get('id')) != video_id:
        raise ResolverFailure('response', 'resolved video ID mismatch')
    info = _media_fields(payload, trusted_fake_ip_domains=trusted_fake_ip_domains)
    formats = payload.get('formats')
    if isinstance(formats, list):
        info['formats'] = [_media_fields(item, trusted_fake_ip_domains=trusted_fake_ip_domains) for item in formats
                           if isinstance(item, Mapping) and item.get('url')]
    if not info.get('url') and not info.get('formats'):
        yield None
        return
    info.update(id=video_id, title=str(payload.get('title') or video_id), _type='video')
    directory = runtime_root / 'temp'
    directory.mkdir(parents=True, exist_ok=True)
    path = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', suffix='.info.json',
                                         prefix='download-', dir=directory, delete=False) as stream:
            path = Path(stream.name)
            json.dump(info, stream, ensure_ascii=True)
        yield path
    finally:
        if path is not None:
            path.unlink(missing_ok=True)

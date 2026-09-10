import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.db.types import Platform
from app.platforms.base import MediaDescriptor, MediaStream, VideoDescriptor
from app.platforms.errors import (
    PlatformAccessDeniedError,
    PlatformError,
    PlatformLoginRequiredError,
    PlatformRateLimitedError,
    PlatformResponseError,
    PlatformTimeoutError,
    PlatformVerificationRequiredError,
    ResolverFailure,
    VideoNotFoundError,
)

_TIMESTAMP = re.compile(
    r"(?P<hours>\d{2}):(?P<minutes>\d{2}):(?P<seconds>\d{2})[.,](?P<millis>\d{3})"
)


def map_resolver_failure(error: ResolverFailure, label: str) -> PlatformError:
    mapping: dict[str, type[PlatformError]] = {
        "login_required": PlatformLoginRequiredError,
        "access_denied": PlatformAccessDeniedError,
        "verification_required": PlatformVerificationRequiredError,
        "rate_limited": PlatformRateLimitedError,
        "not_found": VideoNotFoundError,
        "timeout": PlatformTimeoutError,
    }
    error_type = mapping.get(error.code, PlatformResponseError)
    messages = {
        "login_required": "login is required",
        "access_denied": "access was denied",
        "verification_required": "manual verification is required",
        "rate_limited": "request rate was limited",
        "not_found": "video was not found",
        "timeout": "metadata resolution timed out",
        "session_refresh": "平台要求更新访问会话，请点击平台检查后重试；不一定是未登录",
    }
    return error_type(f"{label}: {messages.get(error.code, 'platform response failed')}")


def map_video(
    info: Mapping[str, Any], platform: Platform, fallback_url: str
) -> VideoDescriptor:
    video_id = str(info.get("id") or "").strip()
    title = str(info.get("title") or "").strip()
    if not video_id or not title:
        raise PlatformResponseError("Platform response is missing video ID or title")
    author_value = info.get("uploader") or info.get("channel") or info.get("creator")
    cover_value = info.get("thumbnail")
    duration_value = info.get("duration")
    try:
        duration = float(duration_value) if duration_value is not None else None
    except (TypeError, ValueError) as error:
        raise PlatformResponseError("Platform response has invalid duration") from error
    return VideoDescriptor(
        platform=platform,
        video_id=video_id,
        url=str(info.get("webpage_url") or fallback_url),
        title=title,
        author=str(author_value).strip() if author_value else None,
        cover_url=str(cover_value) if cover_value else None,
        duration_seconds=duration,
    )


def find_chinese_subtitle(
    info: Mapping[str, Any],
) -> tuple[str, str, str, str] | None:
    for field, source_kind in (
        ("subtitles", "platform"),
        ("automatic_captions", "platform_ai"),
    ):
        tracks = info.get(field)
        if not isinstance(tracks, Mapping):
            continue
        for language in ("zh-CN", "zh-Hans", "zh", "zh-TW"):
            variants = tracks.get(language)
            if not isinstance(variants, Sequence) or isinstance(variants, (str, bytes)):
                continue
            for variant in variants:
                if isinstance(variant, Mapping) and variant.get("url"):
                    return (
                        language,
                        source_kind,
                        str(variant["url"]),
                        str(variant.get("ext") or ""),
                    )
    return None


def map_media(info: Mapping[str, Any], webpage_url: str) -> MediaDescriptor:
    candidates = info.get("requested_downloads") or info.get("formats") or ()
    streams: list[MediaStream] = []
    if isinstance(candidates, Sequence) and not isinstance(candidates, (str, bytes)):
        for candidate in candidates:
            if not isinstance(candidate, Mapping) or not candidate.get("url"):
                continue
            vcodec = str(candidate.get("vcodec") or "none")
            acodec = str(candidate.get("acodec") or "none")
            streams.append(
                MediaStream(
                    format_id=str(candidate.get("format_id"))
                    if candidate.get("format_id") is not None
                    else None,
                    url=str(candidate["url"]),
                    extension=str(candidate.get("ext"))
                    if candidate.get("ext")
                    else None,
                    has_video=vcodec != "none",
                    has_audio=acodec != "none",
                )
            )
    if not streams:
        raise PlatformResponseError("Platform response contains no usable media streams")
    return MediaDescriptor(webpage_url=webpage_url, streams=tuple(streams))


def parse_vtt_timestamp(value: str) -> float:
    match = _TIMESTAMP.fullmatch(value.strip())
    if match is None:
        raise PlatformResponseError(f"Invalid subtitle timestamp: {value}")
    return (
        int(match.group("hours")) * 3600
        + int(match.group("minutes")) * 60
        + int(match.group("seconds"))
        + int(match.group("millis")) / 1000
    )

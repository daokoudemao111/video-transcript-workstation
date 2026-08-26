import json
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol
from urllib.parse import SplitResult, urlsplit

import httpx

from app.db.types import Platform
from app.platforms.base import (
    MediaDescriptor,
    MetadataResolver,
    ShortLinkResolver,
    SubtitleDocument,
    SubtitleFetcher,
    SubtitleSegmentData,
    VideoDescriptor,
)
from app.platforms.collections import CollectionSummary, CollectionVideo
from app.platforms.errors import (
    InvalidVideoUrlError,
    PlatformLoginRequiredError,
    PlatformResponseError,
    ResolverFailure,
)
from app.platforms.payloads import (
    find_chinese_subtitle,
    map_media,
    map_resolver_failure,
    map_video,
)

_BILIBILI_ID = re.compile(r"(?:BV[0-9A-Za-z]{10}|av[0-9]+)")


class BilibiliSubtitleResolver(Protocol):
    def find_track(self, video: VideoDescriptor) -> tuple[str, str, str] | None: ...


class AuthenticatedBilibiliSubtitleResolver:
    def __init__(
        self,
        cookie_provider: Callable[[], Sequence[Mapping[str, Any]]],
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self._cookie_provider = cookie_provider
        self._client = client

    def find_track(self, video: VideoDescriptor) -> tuple[str, str, str] | None:
        cookies = self._cookie_provider()
        cookie_header = "; ".join(
            f"{item.get('name')}={item.get('value')}"
            for item in cookies
            if item.get("name") and item.get("value")
        )
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 Chrome/127.0.0.0 Safari/537.36"
            ),
            "Referer": video.url,
        }
        if cookie_header:
            headers["Cookie"] = cookie_header
        owned_client = self._client is None
        client = self._client or httpx.Client(
            timeout=8.0, follow_redirects=False, trust_env=False
        )
        try:
            view_params = (
                {"bvid": video.video_id}
                if video.video_id.startswith("BV")
                else {"aid": video.video_id.removeprefix("av")}
            )
            view = _get_json(
                client,
                "https://api.bilibili.com/x/web-interface/view",
                view_params,
                headers,
            )
            view_data = view.get("data")
            if not isinstance(view_data, Mapping):
                raise PlatformResponseError("Bilibili video response is malformed")
            player = _get_json(
                client,
                "https://api.bilibili.com/x/player/v2",
                {"aid": view_data.get("aid"), "cid": view_data.get("cid")},
                headers,
            )
            tracks = _player_subtitle_tracks(player)
            selected = _choose_chinese_track(tracks)
            if selected is None:
                return None
            language = str(selected.get("lan") or "zh")
            subtitle_url = str(selected.get("subtitle_url") or "")
            if subtitle_url.startswith("//"):
                subtitle_url = f"https:{subtitle_url}"
            source_kind = "platform_ai" if language.startswith("ai-") else "platform"
            return language, source_kind, subtitle_url
        finally:
            if owned_client:
                client.close()


class BilibiliCollectionProvider:
    platform = Platform.BILIBILI

    def __init__(
        self,
        cookie_provider: Callable[[], Sequence[Mapping[str, Any]]],
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self._cookie_provider = cookie_provider
        self._client = client

    def list_collections(self) -> tuple[CollectionSummary, ...]:
        nav = self._request("https://api.bilibili.com/x/web-interface/nav")
        nav_data = nav.get("data")
        up_mid = nav_data.get("mid") if isinstance(nav_data, Mapping) else None
        if up_mid is None:
            raise PlatformLoginRequiredError("Bilibili login is required")
        payload = self._request(
            "https://api.bilibili.com/x/v3/fav/folder/created/list-all",
            params={"up_mid": up_mid},
        )
        data = payload.get("data")
        folders = data.get("list") if isinstance(data, Mapping) else None
        if not isinstance(folders, Sequence) or isinstance(folders, (str, bytes)):
            raise PlatformResponseError("Bilibili collection response is malformed")
        return tuple(
            CollectionSummary(
                self.platform,
                str(folder.get("id")),
                str(folder.get("title") or "未命名收藏夹"),
                int(folder["media_count"]) if folder.get("media_count") is not None else None,
            )
            for folder in folders
            if isinstance(folder, Mapping) and folder.get("id") is not None
        )

    def list_videos(
        self, collection_id: str, *, page: int, page_size: int
    ) -> tuple[CollectionVideo, ...]:
        if page < 1 or page_size < 1 or page_size > 100:
            raise ValueError("collection page parameters are invalid")
        payload = self._request(
            "https://api.bilibili.com/x/v3/fav/resource/list",
            params={"media_id": collection_id, "pn": page, "ps": page_size, "platform": "web"},
        )
        data = payload.get("data")
        medias = data.get("medias") if isinstance(data, Mapping) else None
        if medias is None:
            return ()
        if not isinstance(medias, Sequence) or isinstance(medias, (str, bytes)):
            raise PlatformResponseError("Bilibili collection video response is malformed")
        result: list[CollectionVideo] = []
        for media in medias:
            if not isinstance(media, Mapping) or not media.get("bvid"):
                continue
            upper = media.get("upper")
            author = upper.get("name") if isinstance(upper, Mapping) else None
            cover = str(media.get("cover") or "")
            if cover.startswith("//"):
                cover = f"https:{cover}"
            result.append(
                CollectionVideo(
                    self.platform,
                    str(media["bvid"]),
                    str(media.get("title") or media["bvid"]),
                    f"https://www.bilibili.com/video/{media['bvid']}",
                    cover or None,
                    float(media["duration"]) if media.get("duration") is not None else None,
                    str(author) if author else None,
                )
            )
        return tuple(result)

    def _request(
        self,
        url: str,
        *,
        params: Mapping[str, object] | None = None,
    ) -> Mapping[str, Any]:
        cookie_header = "; ".join(
            f"{item.get('name')}={item.get('value')}"
            for item in self._cookie_provider()
            if item.get("name") and item.get("value")
        )
        headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"}
        if cookie_header:
            headers["Cookie"] = cookie_header
        owned_client = self._client is None
        client = self._client or httpx.Client(timeout=8.0, trust_env=False)
        try:
            return _get_json(client, url, params or {}, headers)
        finally:
            if owned_client:
                client.close()



def _get_json(
    client: httpx.Client,
    url: str,
    params: Mapping[str, object],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    try:
        response = client.get(url, params=params, headers=headers)
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise PlatformResponseError("Bilibili subtitle API request failed") from error
    if not isinstance(payload, Mapping) or payload.get("code") != 0:
        raise PlatformResponseError("Bilibili subtitle API rejected the request")
    return payload


def _player_subtitle_tracks(payload: Mapping[str, Any]) -> Sequence[Mapping[str, Any]]:
    data = payload.get("data")
    subtitle = data.get("subtitle") if isinstance(data, Mapping) else None
    tracks = subtitle.get("subtitles") if isinstance(subtitle, Mapping) else None
    if not isinstance(tracks, Sequence) or isinstance(tracks, (str, bytes)):
        return ()
    return tuple(item for item in tracks if isinstance(item, Mapping))


def _choose_chinese_track(
    tracks: Sequence[Mapping[str, Any]],
) -> Mapping[str, Any] | None:
    priorities = ("zh-CN", "zh-Hans", "zh", "ai-zh", "zh-TW")
    for language in priorities:
        for track in tracks:
            if track.get("lan") == language and track.get("subtitle_url"):
                return track
    return None


def _split_http_url(url: str) -> SplitResult | None:
    parsed = urlsplit(url.strip())
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return None
    return parsed


class BilibiliAdapter:
    platform = Platform.BILIBILI

    def __init__(
        self,
        resolver: MetadataResolver | None = None,
        subtitle_fetcher: SubtitleFetcher | None = None,
        short_link_resolver: ShortLinkResolver | None = None,
        subtitle_resolver: BilibiliSubtitleResolver | None = None,
    ) -> None:
        self._resolver = resolver
        self._subtitle_fetcher = subtitle_fetcher
        self._short_link_resolver = short_link_resolver
        self._subtitle_resolver = subtitle_resolver

    def can_handle(self, url: str) -> bool:
        parsed = _split_http_url(url)
        if parsed is None:
            return False
        host = parsed.hostname.lower()
        if host == "b23.tv":
            return bool(parsed.path.strip("/"))
        if host != "bilibili.com" and not host.endswith(".bilibili.com"):
            return False
        return self._path_video_id(parsed.path) is not None

    def extract_video_id(self, url: str) -> str:
        parsed = _split_http_url(url)
        if parsed is None or not self.can_handle(url):
            raise InvalidVideoUrlError("Invalid Bilibili video URL")
        if parsed.hostname.lower() == "b23.tv":
            raise InvalidVideoUrlError(
                "Bilibili short URL must resolve before extracting video ID"
            )
        video_id = self._path_video_id(parsed.path)
        if video_id is None:
            raise InvalidVideoUrlError("Bilibili video ID is missing")
        return video_id

    def normalize_url(self, url: str) -> str:
        parsed = _split_http_url(url)
        if parsed is None or not self.can_handle(url):
            raise InvalidVideoUrlError("Invalid Bilibili video URL")
        if parsed.hostname.lower() == "b23.tv":
            token = parsed.path.strip("/").split("/", maxsplit=1)[0]
            return f"https://b23.tv/{token}"
        return f"https://www.bilibili.com/video/{self.extract_video_id(url)}"

    def resolve_video(
        self,
        url: str,
        *,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> VideoDescriptor:
        normalized = self.normalize_url(url)
        if urlsplit(normalized).hostname == "b23.tv":
            if self._short_link_resolver is None:
                raise PlatformResponseError(
                    "Bilibili safe short-link resolver is not configured"
                )
            normalized = self.normalize_url(self._short_link_resolver(normalized))
            if urlsplit(normalized).hostname == "b23.tv":
                raise PlatformResponseError("Bilibili short link did not resolve")
        if self._resolver is None:
            video_id = self.extract_video_id(normalized)
            return VideoDescriptor(
                platform=self.platform,
                video_id=video_id,
                url=normalized,
                title=video_id,
                author=None,
                cover_url=None,
                duration_seconds=None,
            )
        return map_video(
            self._extract(normalized, cancel_requested=cancel_requested),
            self.platform,
            normalized,
        )

    def fetch_subtitles(
        self,
        video: VideoDescriptor,
        *,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> SubtitleDocument | None:
        track = find_chinese_subtitle(
            self._extract(video.url, cancel_requested=cancel_requested)
        )
        if track is None and self._subtitle_resolver is not None:
            fallback = self._subtitle_resolver.find_track(video)
            if fallback is not None:
                language, source_kind, subtitle_url = fallback
                track = (language, source_kind, subtitle_url, "json")
        if track is None:
            return None
        language, source_kind, subtitle_url, _extension = track
        if self._subtitle_fetcher is None:
            raise PlatformResponseError("Bilibili subtitle fetcher is not configured")
        try:
            payload = json.loads(self._subtitle_fetcher.fetch(subtitle_url))
            body = payload["body"]
            segments = tuple(
                SubtitleSegmentData(
                    start_seconds=float(item["from"]),
                    end_seconds=float(item["to"]),
                    text=str(item["content"]).strip(),
                )
                for item in body
                if str(item.get("content") or "").strip()
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            raise PlatformResponseError("Bilibili subtitle response is malformed") from error
        return SubtitleDocument(language, source_kind, segments)

    def resolve_media(
        self,
        video: VideoDescriptor,
        *,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> MediaDescriptor:
        return map_media(
            self._extract(video.url, cancel_requested=cancel_requested), video.url
        )

    def _extract(
        self,
        url: str,
        *,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> Mapping[str, Any]:
        if self._resolver is None:
            raise PlatformResponseError("Bilibili metadata resolver is not configured")
        try:
            return self._resolver.extract(url, cancel_requested=cancel_requested)
        except ResolverFailure as error:
            raise map_resolver_failure(error, "Bilibili") from error

    @staticmethod
    def _path_video_id(path: str) -> str | None:
        parts = [part for part in path.split("/") if part]
        if len(parts) < 2 or parts[0].lower() != "video":
            return None
        candidate = parts[1]
        return candidate if _BILIBILI_ID.fullmatch(candidate) else None

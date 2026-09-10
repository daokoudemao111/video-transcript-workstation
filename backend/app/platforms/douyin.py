import re
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import SplitResult, parse_qs, urlsplit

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
from app.platforms.errors import InvalidVideoUrlError, PlatformResponseError, ResolverFailure
from app.platforms.payloads import (
    find_chinese_subtitle,
    map_media,
    map_resolver_failure,
    map_video,
    parse_vtt_timestamp,
)

_DOUYIN_ID = re.compile(r"[0-9]{8,}")


class DouyinCollectionProvider:
    platform = Platform.DOUYIN
    COLLECTION_URL = (
        "https://www.douyin.com/user/self?from_tab_name=main&"
        "locate=collection&showTab=favorite_collection"
    )

    def __init__(
        self,
        page_provider: Callable[[], Any],
        page_runner: Callable[[Callable[[Any], Any]], Any] | None = None,
    ) -> None:
        self._page_provider = page_provider
        self._page_runner = page_runner

    def list_collections(self) -> tuple[CollectionSummary, ...]:
        return (CollectionSummary(self.platform, "default", "我的收藏", None),)

    def list_videos(
        self, collection_id: str, *, page: int, page_size: int
    ) -> tuple[CollectionVideo, ...]:
        if collection_id != "default" or page < 1 or page_size < 1 or page_size > 100:
            raise ValueError("collection page parameters are invalid")
        def read_cards(page_object: Any) -> Any:
            page_object.goto(self.COLLECTION_URL, wait_until="domcontentloaded")
            wait_for_timeout = getattr(page_object, "wait_for_timeout", None)
            if callable(wait_for_timeout):
                wait_for_timeout(3000)
            target_count = page * page_size
            target_start = (page - 1) * page_size
            max_rounds = min(max(30, page * 10), 60)
            stable_round_limit = 8
            return page_object.locator("a[href*='/video/']").evaluate_all(
                f"""
            async () => {{
              const cards = new Map();
              const meaningful = (value) => typeof value === 'string' ? value.trim() : '';
              window.scrollTo(0, 0);
              await new Promise((resolve) => setTimeout(resolve, 200));
              let stableRounds = 0;
              let previousSignature = '';
              for (let round = 0; round < {max_rounds}; round += 1) {{
                const elements = [...document.querySelectorAll("a[href*='/video/']")];
                for (const element of elements) {{
                  const href = meaningful(element.href);
                  if (!href) continue;
                  const existing = cards.get(href) || {{}};
                  const image = element.querySelector('img');
                  const coverUrl = meaningful(image?.currentSrc) || meaningful(image?.src) || meaningful(image?.getAttribute('data-src')) || meaningful(image?.getAttribute('data-original'));
                  cards.set(href, {{
                    href,
                    title: meaningful(element.innerText) || meaningful(element.getAttribute('aria-label')) || existing.title || '',
                    author: meaningful(element.getAttribute('data-author')) || existing.author || '',
                    cover_url: coverUrl || existing.cover_url || ''
                  }});
                }}
                const coveredCount = [...cards.values()].filter((card) => Boolean(card.cover_url)).length;
                const targetCards = [...cards.values()].slice({target_start}, {target_count});
                if (cards.size >= {target_count} &&
                    targetCards.length === {target_count - target_start} &&
                    targetCards.every((card) => Boolean(card.cover_url))) break;
                const scrollHeight = document.documentElement.scrollHeight;
                const lastHref = meaningful(elements.at(-1)?.href);
                const atBottom = window.scrollY + window.innerHeight >= scrollHeight - 2;
                const signature = JSON.stringify([
                  cards.size,
                  coveredCount,
                  scrollHeight,
                  window.scrollY,
                  lastHref,
                  atBottom,
                ]);
                stableRounds = signature === previousSignature ? stableRounds + 1 : 0;
                if (stableRounds >= {stable_round_limit} && atBottom) break;
                previousSignature = signature;
                window.scrollTo(0, scrollHeight);
                await new Promise((resolve) => setTimeout(resolve, 800));
              }}
              return [...cards.values()];
            }}
            """
            )

        if self._page_runner is not None:
            cards = self._page_runner(read_cards)
        else:
            cards = read_cards(self._page_provider())
        result: list[CollectionVideo] = []
        seen: set[str] = set()
        for card in cards:
            if not isinstance(card, Mapping):
                continue
            href = str(card.get("href") or "")
            video_id_match = _DOUYIN_ID.search(href)
            if video_id_match is None:
                continue
            video_id = video_id_match.group(0)
            if video_id in seen:
                continue
            seen.add(video_id)
            result.append(
                CollectionVideo(
                    self.platform,
                    video_id,
                    str(card.get("title") or video_id).strip(),
                    f"https://www.douyin.com/video/{video_id}",
                    str(card.get("cover_url") or "") or None,
                    None,
                    str(card.get("author") or "") or None,
                )
            )
        start = (page - 1) * page_size
        return tuple(result[start : start + page_size])


def _split_http_url(url: str) -> SplitResult | None:
    parsed = urlsplit(url.strip())
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return None
    return parsed


class DouyinAdapter:
    platform = Platform.DOUYIN

    def __init__(
        self,
        resolver: MetadataResolver | None = None,
        subtitle_fetcher: SubtitleFetcher | None = None,
        short_link_resolver: ShortLinkResolver | None = None,
    ) -> None:
        self._resolver = resolver
        self._subtitle_fetcher = subtitle_fetcher
        self._short_link_resolver = short_link_resolver

    def can_handle(self, url: str) -> bool:
        parsed = _split_http_url(url)
        if parsed is None:
            return False
        host = parsed.hostname.lower()
        if host == "v.douyin.com":
            return bool(parsed.path.strip("/"))
        if host == "douyin.com" or host.endswith(".douyin.com"):
            return (
                self._path_video_id(parsed.path) is not None
                or self._jingxuan_video_id(parsed) is not None
            )
        if host == "iesdouyin.com" or host.endswith(".iesdouyin.com"):
            return self._path_video_id(parsed.path) is not None
        return False

    def extract_video_id(self, url: str) -> str:
        parsed = _split_http_url(url)
        if parsed is None or not self.can_handle(url):
            raise InvalidVideoUrlError("Invalid Douyin video URL")
        if parsed.hostname.lower() == "v.douyin.com":
            raise InvalidVideoUrlError(
                "Douyin short URL must resolve before extracting video ID"
            )
        video_id = self._path_video_id(parsed.path) or self._jingxuan_video_id(parsed)
        if video_id is None:
            raise InvalidVideoUrlError("Douyin video ID is missing")
        return video_id

    def normalize_url(self, url: str) -> str:
        parsed = _split_http_url(url)
        if parsed is None or not self.can_handle(url):
            raise InvalidVideoUrlError("Invalid Douyin video URL")
        if parsed.hostname.lower() == "v.douyin.com":
            token = parsed.path.strip("/").split("/", maxsplit=1)[0]
            return f"https://v.douyin.com/{token}"
        return f"https://www.douyin.com/video/{self.extract_video_id(url)}"

    def resolve_video(
        self,
        url: str,
        *,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> VideoDescriptor:
        normalized = self.normalize_url(url)
        if urlsplit(normalized).hostname == "v.douyin.com":
            if self._short_link_resolver is None:
                raise PlatformResponseError(
                    "Douyin safe short-link resolver is not configured"
                )
            normalized = self.normalize_url(self._short_link_resolver(normalized))
            if urlsplit(normalized).hostname == "v.douyin.com":
                raise PlatformResponseError("Douyin short link did not resolve")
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
        if track is None:
            return None
        language, source_kind, subtitle_url, _extension = track
        if self._subtitle_fetcher is None:
            raise PlatformResponseError("Douyin subtitle fetcher is not configured")
        content = self._subtitle_fetcher.fetch(subtitle_url)
        segments: list[SubtitleSegmentData] = []
        blocks = re.split(r"\r?\n\r?\n", content.strip())
        for block in blocks:
            lines = [line.strip() for line in block.splitlines() if line.strip()]
            timing_index = next((index for index, line in enumerate(lines) if " --> " in line), None)
            if timing_index is None:
                continue
            start_value, end_value = lines[timing_index].split(" --> ", maxsplit=1)
            text = "\n".join(lines[timing_index + 1 :]).strip()
            if text:
                segments.append(
                    SubtitleSegmentData(
                        parse_vtt_timestamp(start_value),
                        parse_vtt_timestamp(end_value.split()[0]),
                        text,
                    )
                )
        if not segments:
            raise PlatformResponseError("Douyin subtitle response is malformed")
        return SubtitleDocument(language, source_kind, tuple(segments))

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
            raise PlatformResponseError("Douyin metadata resolver is not configured")
        try:
            return self._resolver.extract(url, cancel_requested=cancel_requested)
        except ResolverFailure as error:
            raise map_resolver_failure(error, "Douyin") from error

    @staticmethod
    def _path_video_id(path: str) -> str | None:
        parts = [part for part in path.split("/") if part]
        if len(parts) >= 2 and parts[0].lower() == "video":
            candidate = parts[1]
        elif len(parts) >= 3 and parts[:2] == ["share", "video"]:
            candidate = parts[2]
        else:
            return None
        return candidate if _DOUYIN_ID.fullmatch(candidate) else None

    @staticmethod
    def _jingxuan_video_id(parsed: SplitResult) -> str | None:
        if parsed.path.rstrip("/").lower() != "/jingxuan":
            return None
        values = parse_qs(parsed.query, keep_blank_values=True).get("modal_id", [])
        if len(values) != 1:
            return None
        return values[0] if _DOUYIN_ID.fullmatch(values[0]) else None

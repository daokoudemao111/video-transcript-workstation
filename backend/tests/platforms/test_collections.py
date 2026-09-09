from __future__ import annotations

import httpx
from app.db.types import Platform
from app.platforms.bilibili import BilibiliCollectionProvider
from app.platforms.collections import CollectionSummary, CollectionVideo
from app.platforms.douyin import DouyinCollectionProvider


def test_collection_records_keep_platform_identity_and_cover() -> None:
    collection = CollectionSummary(Platform.BILIBILI, "12", "稍后再看", 3)
    video = CollectionVideo(
        Platform.BILIBILI,
        "BV1xx411c7mD",
        "示例视频",
        "https://www.bilibili.com/video/BV1xx411c7mD",
        "https://i.example/cover.jpg",
        12.5,
        "作者",
    )

    assert collection.platform is Platform.BILIBILI
    assert collection.count == 3
    assert video.cover_url.endswith("cover.jpg")


def test_bilibili_collection_provider_reads_folders_and_paginates_videos() -> None:
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path.endswith("/folder/created/list-all"):
            payload = {"code": 0, "data": {"list": [{"id": 12, "title": "我的收藏", "media_count": 1}]}}
        elif request.url.path.endswith("/fav/resource/list"):
            payload = {
                "code": 0,
                "data": {
                    "medias": [
                        {
                            "bvid": "BV1xx411c7mD",
                            "title": "收藏视频",
                            "cover": "//i.example/cover.jpg",
                            "upper": {"name": "作者"},
                            "duration": 12,
                        }
                    ]
                },
            }
        else:
            payload = {"code": 0, "data": {"mid": 99}}
        return httpx.Response(200, json=payload, request=request)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        provider = BilibiliCollectionProvider(
            cookie_provider=lambda: ({"name": "SESSDATA", "value": "secret"},),
            client=client,
        )
        collections = provider.list_collections()
        videos = provider.list_videos("12", page=2, page_size=10)

    assert collections == (CollectionSummary(Platform.BILIBILI, "12", "我的收藏", 1),)
    assert videos == (
        CollectionVideo(
            Platform.BILIBILI,
            "BV1xx411c7mD",
            "收藏视频",
            "https://www.bilibili.com/video/BV1xx411c7mD",
            "https://i.example/cover.jpg",
            12.0,
            "作者",
        ),
    )
    assert calls[-1].url.params["pn"] == "2"
    assert "SESSDATA=secret" in calls[-1].headers["cookie"]


def test_douyin_collection_provider_reads_visible_video_cards() -> None:
    class Locator:
        def evaluate_all(self, _script: str) -> list[dict[str, str]]:
            return [
                {
                    "href": "https://www.douyin.com/video/7380000000000000000",
                    "title": "抖音收藏视频",
                    "author": "抖音作者",
                    "cover_url": "https://p.example/cover.jpg",
                }
            ]

    class Page:
        def goto(self, _url: str, *, wait_until: str) -> None:
            assert wait_until == "domcontentloaded"

        def wait_for_timeout(self, milliseconds: int) -> None:
            assert milliseconds == 3000

        def locator(self, _selector: str) -> Locator:
            return Locator()

    runner_calls: list[bool] = []

    def runner(action):
        runner_calls.append(True)
        return action(Page())

    provider = DouyinCollectionProvider(lambda: Page(), page_runner=runner)

    collections = provider.list_collections()
    videos = provider.list_videos("default", page=1, page_size=10)

    assert collections == (CollectionSummary(Platform.DOUYIN, "default", "我的收藏", None),)
    assert videos[0].video_id == "7380000000000000000"
    assert videos[0].cover_url == "https://p.example/cover.jpg"
    assert runner_calls == [True]
    assert "showTab=favorite_collection" in DouyinCollectionProvider.COLLECTION_URL


def test_douyin_collection_provider_refreshes_lazy_loaded_covers() -> None:
    scripts: list[str] = []

    class Locator:
        def evaluate_all(self, script: str) -> list[dict[str, str]]:
            scripts.append(script)
            return []

    class Page:
        def goto(self, _url: str, *, wait_until: str) -> None:
            assert wait_until == "domcontentloaded"

        def wait_for_timeout(self, milliseconds: int) -> None:
            assert milliseconds == 3000

        def locator(self, _selector: str) -> Locator:
            return Locator()

    DouyinCollectionProvider(lambda: Page()).list_videos("default", page=2, page_size=10)

    assert len(scripts) == 1
    script = scripts[0]
    assert "cards.has(href)) continue" not in script
    assert "const existing = cards.get(href) || {};" in script
    assert "image?.currentSrc" in script
    assert "image?.src" in script
    assert "image?.getAttribute('data-src')" in script
    assert "image?.getAttribute('data-original')" in script
    assert "cover_url: coverUrl || existing.cover_url || ''" in script
    assert "const coveredCount" in script
    assert "cards.size === previousCardCount" in script
    assert "coveredCount === previousCoveredCount" in script
    assert "targetCards.every((card) => Boolean(card.cover_url))" in script


def test_douyin_collection_provider_scrolls_and_slices_later_pages() -> None:
    cards = [
        {
            "href": f"https://www.douyin.com/video/{7380000000000000000 + index}",
            "title": f"收藏视频 {index}",
            "author": "作者",
            "cover_url": "",
        }
        for index in range(15)
    ]

    class Locator:
        def evaluate_all(self, script: str) -> list[dict[str, str]]:
            assert "window.scrollTo" in script
            assert "cards.size >= 20" in script
            return cards

    class Page:
        def goto(self, _url: str, *, wait_until: str) -> None:
            assert wait_until == "domcontentloaded"

        def wait_for_timeout(self, milliseconds: int) -> None:
            assert milliseconds == 3000

        def locator(self, _selector: str) -> Locator:
            return Locator()

    videos = DouyinCollectionProvider(lambda: Page()).list_videos(
        "default", page=2, page_size=10
    )

    assert [video.title for video in videos] == [f"收藏视频 {index}" for index in range(10, 15)]

from __future__ import annotations

import json
import shutil
import subprocess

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


def test_douyin_collection_provider_preserves_meaningful_metadata_across_rounds() -> None:
    node = shutil.which("node")
    assert node is not None
    rounds = [
        [
            {
                "href": "https://www.douyin.com/video/7380000000000000000",
                "innerText": "首轮标题",
                "aria-label": "首轮备用标题",
                "data-author": "首轮作者",
                "currentSrc": "https://p.example/first.jpg",
                "src": "https://p.example/first-src.jpg",
                "data-src": "https://p.example/first-data-src.jpg",
                "data-original": "https://p.example/first-original.jpg",
            }
        ],
        [
            {
                "href": "https://www.douyin.com/video/7380000000000000000",
                "innerText": " \n ",
                "aria-label": "\t",
                "data-author": "  ",
                "currentSrc": " \n",
                "src": "\t",
                "data-src": "  ",
                "data-original": " https://p.example/lazy-original.jpg ",
            },
            {
                "href": "https://www.douyin.com/video/7380000000000000001",
                "innerText": "第二个标题",
                "data-author": "第二个作者",
                "currentSrc": " ",
                "src": "\t",
                "data-src": "  ",
                "data-original": "\n",
            },
            {
                "href": "   ",
                "innerText": "无效链接不应计数",
                "data-author": "无效作者",
                "currentSrc": "https://p.example/invalid.jpg",
            },
        ],
        [
            {
                "href": "https://www.douyin.com/video/7380000000000000000",
                "innerText": " ",
                "data-author": "\t",
                "currentSrc": " ",
                "src": " ",
                "data-src": " ",
                "data-original": " https://p.example/lazy-original.jpg ",
            },
            {
                "href": "https://www.douyin.com/video/7380000000000000001",
                "innerText": "第二个标题",
                "data-author": "第二个作者",
                "currentSrc": "https://p.example/second.jpg",
            },
        ],
    ]

    class Locator:
        def evaluate_all(self, script: str) -> list[dict[str, str]]:
            harness = f"""
const rounds = {json.dumps(rounds, ensure_ascii=False)};
let round = 0;
let scrolls = 0;
const makeElement = (value) => ({{
  href: value.href,
  innerText: value.innerText,
  getAttribute: (name) => value[name] ?? null,
  querySelector: (selector) => selector === 'img' ? ({{
    currentSrc: value.currentSrc,
    src: value.src,
    getAttribute: (name) => value[name] ?? null,
  }}) : null,
}});
global.document = {{
  documentElement: {{scrollHeight: 100}},
  querySelectorAll: () => rounds[Math.min(round, rounds.length - 1)].map(makeElement),
}};
global.window = {{
  scrollY: 0,
  innerHeight: 50,
  scrollTo: (_x, y) => {{
    scrolls += 1;
    global.window.scrollY = y;
    if (y > 0) round += 1;
  }},
}};
global.setTimeout = (resolve) => resolve();
const collect = {script};
collect().then((cards) => process.stdout.write(JSON.stringify({{cards, scrolls}})));
"""
            completed = subprocess.run(
                [node, "-e", harness],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            result = json.loads(completed.stdout)
            assert result["scrolls"] == 3
            assert len(result["cards"]) == 2
            return result["cards"]

    class Page:
        def goto(self, _url: str, *, wait_until: str) -> None:
            assert wait_until == "domcontentloaded"

        def wait_for_timeout(self, milliseconds: int) -> None:
            assert milliseconds == 3000

        def locator(self, _selector: str) -> Locator:
            return Locator()

    videos = DouyinCollectionProvider(lambda: Page()).list_videos(
        "default", page=1, page_size=2
    )

    assert [(video.title, video.author, video.cover_url) for video in videos] == [
        ("首轮标题", "首轮作者", "https://p.example/lazy-original.jpg"),
        ("第二个标题", "第二个作者", "https://p.example/second.jpg"),
    ]


def test_douyin_collection_provider_waits_for_delayed_deep_page() -> None:
    node = shutil.which("node")
    assert node is not None

    class Locator:
        def evaluate_all(self, script: str) -> list[dict[str, str]]:
            harness = f"""
let round = 0;
const scrollCalls = [];
const card = (index, covered) => ({{
  href: `https://www.douyin.com/video/${{7380000000000000000n + BigInt(index)}}`,
  innerText: `收藏视频 ${{index}}`,
  getAttribute: (name) => name === 'data-author' ? '作者' : null,
  querySelector: (selector) => selector === 'img' ? ({{
    currentSrc: covered ? `https://p.example/${{index}}.jpg` : '',
    src: '',
    getAttribute: () => null,
  }}) : null,
}});
const currentRoundCards = () => {{
  const count = round >= 4 ? 40 : 30;
  return Array.from({{length: count}}, (_, index) => card(index, index < 30 || round >= 6));
}};
global.document = {{
  documentElement: {{get scrollHeight() {{ return round >= 4 ? 1400 : 1000; }}}},
  querySelectorAll: () => currentRoundCards(),
}};
global.window = {{
  scrollY: 900,
  innerHeight: 600,
  scrollTo: (x, y) => {{
    scrollCalls.push([x, y]);
    global.window.scrollY = y;
    if (y > 0) round += 1;
  }},
}};
global.setTimeout = (resolve) => resolve();
const collect = {script};
collect().then((cards) => process.stdout.write(JSON.stringify({{cards, scrollCalls, round}})));
"""
            completed = subprocess.run(
                [node, "-e", harness],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            result = json.loads(completed.stdout)
            assert result["scrollCalls"][0] == [0, 0]
            assert result["round"] >= 6
            assert len(result["cards"]) == 40
            assert all(card["cover_url"] for card in result["cards"][30:40])
            return result["cards"]

    class Page:
        def goto(self, _url: str, *, wait_until: str) -> None:
            assert wait_until == "domcontentloaded"

        def wait_for_timeout(self, milliseconds: int) -> None:
            assert milliseconds == 3000

        def locator(self, _selector: str) -> Locator:
            return Locator()

    videos = DouyinCollectionProvider(lambda: Page()).list_videos(
        "default", page=4, page_size=10
    )

    assert len(videos) == 10
    assert all(video.cover_url for video in videos)


def test_douyin_collection_provider_has_bounded_stable_end() -> None:
    node = shutil.which("node")
    assert node is not None

    class Locator:
        def evaluate_all(self, script: str) -> list[dict[str, str]]:
            harness = f"""
let bottomScrolls = 0;
const makeElement = (index) => ({{
  href: `https://www.douyin.com/video/${{7380000000000000000n + BigInt(index)}}`,
  innerText: `收藏视频 ${{index}}`,
  getAttribute: (name) => name === 'data-author' ? '作者' : null,
  querySelector: (selector) => selector === 'img' ? ({{
    currentSrc: `https://p.example/${{index}}.jpg`,
    src: '',
    getAttribute: () => null,
  }}) : null,
}});
global.document = {{
  documentElement: {{scrollHeight: 1000}},
  querySelectorAll: () => Array.from({{length: 5}}, (_, index) => makeElement(index)),
}};
global.window = {{
  scrollY: 500,
  innerHeight: 500,
  scrollTo: (_x, y) => {{
    global.window.scrollY = y;
    if (y > 0) bottomScrolls += 1;
  }},
}};
global.setTimeout = (resolve) => resolve();
const collect = {script};
collect().then((cards) => process.stdout.write(JSON.stringify({{cards, bottomScrolls}})));
"""
            completed = subprocess.run(
                [node, "-e", harness],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            result = json.loads(completed.stdout)
            assert 8 <= result["bottomScrolls"] < 30
            return result["cards"]

    class Page:
        def goto(self, _url: str, *, wait_until: str) -> None:
            assert wait_until == "domcontentloaded"

        def wait_for_timeout(self, milliseconds: int) -> None:
            assert milliseconds == 3000

        def locator(self, _selector: str) -> Locator:
            return Locator()

    videos = DouyinCollectionProvider(lambda: Page()).list_videos(
        "default", page=4, page_size=10
    )

    assert len(videos) == 0


def test_douyin_collection_provider_caps_changing_deep_page_rounds() -> None:
    node = shutil.which("node")
    assert node is not None

    class Locator:
        def evaluate_all(self, script: str) -> list[dict[str, str]]:
            harness = f"""
let bottomScrolls = 0;
const element = {{
  href: 'https://www.douyin.com/video/7380000000000000000',
  innerText: '收藏视频',
  getAttribute: (name) => name === 'data-author' ? '作者' : null,
  querySelector: (selector) => selector === 'img' ? ({{
    currentSrc: 'https://p.example/cover.jpg',
    src: '',
    getAttribute: () => null,
  }}) : null,
}};
global.document = {{
  documentElement: {{get scrollHeight() {{ return 1000 + bottomScrolls; }}}},
  querySelectorAll: () => [element],
}};
global.window = {{
  scrollY: 500,
  innerHeight: 500,
  scrollTo: (_x, y) => {{
    global.window.scrollY = y;
    if (y > 0) bottomScrolls += 1;
  }},
}};
global.setTimeout = (resolve) => resolve();
const collect = {script};
collect().then((cards) => process.stdout.write(JSON.stringify({{cards, bottomScrolls}})));
"""
            completed = subprocess.run(
                [node, "-e", harness],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            result = json.loads(completed.stdout)
            assert result["bottomScrolls"] == 60
            return result["cards"]

    class Page:
        def goto(self, _url: str, *, wait_until: str) -> None:
            assert wait_until == "domcontentloaded"

        def wait_for_timeout(self, milliseconds: int) -> None:
            assert milliseconds == 3000

        def locator(self, _selector: str) -> Locator:
            return Locator()

    videos = DouyinCollectionProvider(lambda: Page()).list_videos(
        "default", page=100, page_size=10
    )

    assert len(videos) == 0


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

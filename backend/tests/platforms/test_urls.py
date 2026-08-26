import pytest
from app.platforms.bilibili import BilibiliAdapter
from app.platforms.douyin import DouyinAdapter
from app.platforms.errors import InvalidVideoUrlError


@pytest.mark.parametrize(
    ("url", "video_id", "normalized"),
    [
        (
            "https://www.bilibili.com/video/BV1xx411c7mD/?spm_id_from=333#reply",
            "BV1xx411c7mD",
            "https://www.bilibili.com/video/BV1xx411c7mD",
        ),
        (
            "http://m.bilibili.com/video/av170001",
            "av170001",
            "https://www.bilibili.com/video/av170001",
        ),
    ],
)
def test_bilibili_normalizes_long_video_urls(
    url: str, video_id: str, normalized: str
) -> None:
    adapter = BilibiliAdapter()

    assert adapter.can_handle(url)
    assert adapter.extract_video_id(url) == video_id
    assert adapter.normalize_url(url) == normalized


def test_bilibili_recognizes_short_link_without_guessing_video_id() -> None:
    adapter = BilibiliAdapter()
    url = "https://b23.tv/AbCd12?share_source=copy_web"

    assert adapter.can_handle(url)
    assert adapter.normalize_url(url) == "https://b23.tv/AbCd12"
    with pytest.raises(InvalidVideoUrlError, match="resolve"):
        adapter.extract_video_id(url)


@pytest.mark.parametrize(
    ("url", "video_id"),
    [
        ("https://www.douyin.com/video/7380000000000000000?modeFrom=", "7380000000000000000"),
        ("https://www.iesdouyin.com/share/video/7390000000000000001/", "7390000000000000001"),
        (
            "https://www.douyin.com/jingxuan?modal_id=7673309251879701766",
            "7673309251879701766",
        ),
    ],
)
def test_douyin_normalizes_long_video_urls(url: str, video_id: str) -> None:
    adapter = DouyinAdapter()

    assert adapter.can_handle(url)
    assert adapter.extract_video_id(url) == video_id
    assert adapter.normalize_url(url) == f"https://www.douyin.com/video/{video_id}"


def test_douyin_recognizes_short_link() -> None:
    adapter = DouyinAdapter()

    assert adapter.can_handle("https://v.douyin.com/iAbCdEf/复制此链接/")
    assert adapter.normalize_url(
        "https://v.douyin.com/iAbCdEf/?previous_page=app_code_link"
    ) == "https://v.douyin.com/iAbCdEf"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.douyin.com/jingxuan",
        "https://www.douyin.com/jingxuan?modal_id=",
        "https://www.douyin.com/jingxuan?modal_id=not-a-video",
        "https://www.douyin.com/jingxuan?modal_id=1234567",
        "https://www.douyin.com/jingxuan?modal_id=7673309251879701766&modal_id=1",
    ],
)
def test_douyin_rejects_jingxuan_without_one_valid_modal_id(url: str) -> None:
    assert not DouyinAdapter().can_handle(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://evilbilibili.com/video/BV1xx411c7mD",
        "https://douyin.com.evil.test/video/7380000000000000000",
        "javascript:alert(1)",
    ],
)
def test_adapters_reject_lookalike_or_non_http_urls(url: str) -> None:
    assert not BilibiliAdapter().can_handle(url)
    assert not DouyinAdapter().can_handle(url)

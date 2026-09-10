import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.media.process import ProcessCancelledError, ProcessExecutionError, ProcessResult
from app.platforms.errors import ResolverFailure
from app.platforms.runtime import DownloadSnapshot


def test_info_file_keeps_media_headers_but_not_paths_or_sensitive_headers(tmp_path: Path):
    from app.platforms.download_info import temporary_download_info
    payload = {'id': '12345678', 'title': 'test', '_filename': 'C:/unwanted',
               'formats': [{'format_id': 'a', 'url': 'https://8.8.8.8/media', 'ext': 'mp4',
                            'http_headers': {'User-Agent': 'test-agent', 'Cookie': 'private',
                                             'Authorization': 'private', 'X-Unapproved': 'private'}}]}
    with temporary_download_info(tmp_path, payload, '12345678') as path:
        data = json.loads(path.read_text())
        assert data['formats'][0]['http_headers'] == {'User-Agent': 'test-agent'}
        assert '_filename' not in data
        assert 'private' not in path.read_text()
    assert not path.exists()


def test_info_rejects_local_media_url(tmp_path: Path):
    from app.platforms.download_info import temporary_download_info
    from app.platforms.errors import UnsafeRedirectError
    with pytest.raises(UnsafeRedirectError), temporary_download_info(
        tmp_path, {'id': '12345678', 'formats': [{'url': 'http://127.0.0.1/private'}]}, '12345678',
    ):
        pass


def _resolve_with_addresses(addresses: list[str]):
    from app.platforms.security import resolve_public_url

    def resolve(url: str, *, trusted_fake_ip_domains=()):
        return resolve_public_url(
            url,
            resolve_host=lambda _host: addresses,
            trusted_fake_ip_domains=trusted_fake_ip_domains,
        )

    return resolve


def test_info_allows_douyin_cdn_fake_ip_only_when_explicitly_trusted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    from app.platforms import download_info
    from app.platforms.errors import UnsafeRedirectError

    monkeypatch.setattr(download_info, 'resolve_public_url', _resolve_with_addresses(['198.18.0.195']))
    payload = {'id': '12345678', 'formats': [
        {'url': 'https://v26-web.douyinvod.com/media.mp4'},
    ]}

    with (
        pytest.raises(UnsafeRedirectError),
        download_info.temporary_download_info(tmp_path, payload, '12345678'),
    ):
        pass
    with download_info.temporary_download_info(
        tmp_path, payload, '12345678', trusted_fake_ip_domains=('douyinvod.com',),
    ) as path:
        assert json.loads(path.read_text())['formats'][0]['url'] == payload['formats'][0]['url']


@pytest.mark.parametrize(
    'host',
    [
        'v26-web.douyinvod.com',
        'v26-default.365yg.com',
        'api-play-hl.amemv.com',
        'api-hl.amemv.com',
    ],
)
def test_douyin_download_trusts_known_cdn_fake_ip_hosts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: str,
) -> None:
    from app.media import douyin_download as module
    from app.platforms import download_info

    monkeypatch.setattr(
        download_info,
        'resolve_public_url',
        _resolve_with_addresses(['198.18.0.195']),
    )
    payload = {
        'id': '12345678',
        'formats': [{'url': f'https://{host}/media.mp4'}],
    }

    with download_info.temporary_download_info(
        tmp_path,
        payload,
        '12345678',
        trusted_fake_ip_domains=module._DOUYIN_MEDIA_TRUSTED_FAKE_IP_DOMAINS,
    ) as path:
        assert json.loads(path.read_text())['formats'][0]['url'] == payload['formats'][0]['url']


@pytest.mark.parametrize(
    ('host', 'address'),
    [
        ('evil-douyinvod.com', '198.18.0.195'),
        ('douyinvod.com.evil.test', '198.18.0.195'),
        ('evil-365yg.com', '198.18.0.195'),
        ('365yg.com.evil.test', '198.18.0.195'),
        ('evil-amemv.com', '198.18.0.195'),
        ('amemv.com.evil.test', '198.18.0.195'),
        ('unknown.example', '198.18.0.195'),
        ('v26-web.douyinvod.com', '127.0.0.1'),
        ('v26-web.douyinvod.com', '10.0.0.5'),
        ('v26-web.douyinvod.com', '192.168.1.5'),
    ],
)
def test_info_douyin_trust_never_allows_untrusted_hosts_or_private_ranges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: str, address: str,
):
    from app.media import douyin_download as module
    from app.platforms import download_info
    from app.platforms.errors import UnsafeRedirectError

    monkeypatch.setattr(download_info, 'resolve_public_url', _resolve_with_addresses([address]))
    payload = {'id': '12345678', 'formats': [{'url': f'https://{host}/media.mp4'}]}

    with pytest.raises(UnsafeRedirectError), download_info.temporary_download_info(
        tmp_path,
        payload,
        '12345678',
        trusted_fake_ip_domains=module._DOUYIN_MEDIA_TRUSTED_FAKE_IP_DOMAINS,
    ):
        pass


def test_info_douyin_trust_keeps_globally_routable_media_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    from app.platforms import download_info

    monkeypatch.setattr(download_info, 'resolve_public_url', _resolve_with_addresses(['8.8.8.8']))
    payload = {'id': '12345678', 'formats': [{'url': 'https://unknown.example/media.mp4'}]}

    with download_info.temporary_download_info(
        tmp_path, payload, '12345678', trusted_fake_ip_domains=('douyinvod.com',),
    ) as path:
        assert json.loads(path.read_text())['formats'][0]['url'] == payload['formats'][0]['url']


def test_douyin_download_passes_trust_only_to_media_info(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    from app.media import douyin_download as module
    from app.platforms import download_info

    monkeypatch.setattr(download_info, 'resolve_public_url', _resolve_with_addresses(['198.18.0.195']))
    paths = []

    class Resolver:
        def download_snapshot(self, *_args, **_kwargs):
            return DownloadSnapshot(
                {'id': '12345678', 'formats': [{'url': 'https://v26-web.douyinvod.com/media.mp4'}]},
                (),
            )

    class Runner:
        def run(self, args, **_kwargs):
            path = Path(args[args.index('--load-info-json') + 1])
            paths.append(path)
            assert path.exists()

    module.download_douyin(
        Runner(), Resolver(), tmp_path,
        SimpleNamespace(video_id='12345678', url='https://www.douyin.com/video/12345678'),
        ['yt-dlp'], None, None,
    )

    assert len(paths) == 1
    assert not paths[0].exists()


def test_info_ignores_invalid_headers(tmp_path: Path):
    from app.platforms.download_info import temporary_download_info
    payload = {'id': '12345678', 'url': 'https://8.8.8.8/media',
               'http_headers': {123: 'bad', 'Referer': 'ok\r\nCookie: secret',
                                'Authorization': 'secret', 'User-Agent': 'safe'}}
    with temporary_download_info(tmp_path, payload, '12345678') as path:
        assert json.loads(path.read_text())['http_headers'] == {'User-Agent': 'safe'}


@pytest.mark.parametrize('failures,expected_calls,raises', [(1, 2, False), (3, 3, True)])
def test_douyin_recovers_with_fresh_snapshot_and_bounded_attempts(
    tmp_path: Path, monkeypatch, failures: int, expected_calls: int, raises: bool,
):
    from app.media import douyin_download as module
    calls = []
    snapshots = []
    refreshed = []
    monkeypatch.setattr(module, 'wait_for_recovery', lambda *_: None)

    class Resolver:
        def download_snapshot(self, url, *, refresh, cancel_requested):
            snapshots.append(refresh)
            return DownloadSnapshot({'id': '12345678', 'title': 'title',
                                     'formats': [{'url': 'https://8.8.8.8/media', 'ext': 'mp4'}]},
                                    ({'name': 'sessionid', 'value': 'secret', 'domain': '.douyin.com'},))

    class Runner:
        def run(self, args, **options):
            calls.append(args)
            assert '--load-info-json' in args
            assert video.url not in args
            assert Path(args[args.index('--cookies') + 1]).exists()
            if len(calls) <= failures:
                raise ProcessExecutionError('download', 1, 'HTTP Error 403: Fresh cookies secret')
            return ProcessResult('', '', 0)

    video = SimpleNamespace(video_id='12345678', url='https://www.douyin.com/video/12345678')
    def run():
        module.download_douyin(Runner(), Resolver(), tmp_path, video, ['yt-dlp'], None,
                              lambda: refreshed.append(True))
    if raises:
        with pytest.raises(module.DouyinDownloadError, match='更新访问会话'):
            run()
    else:
        run()
    assert len(calls) == expected_calls
    assert snapshots == [False] + [True] * (expected_calls - 1)
    assert len(refreshed) == 1
    assert not list((tmp_path / 'temp').glob('*'))
    assert 'secret' not in (tmp_path / 'logs' / 'douyin-12345678.jsonl').read_text()


def test_verification_does_not_retry(tmp_path: Path):
    from app.media.douyin_download import DouyinDownloadError, download_douyin
    class Resolver:
        def download_snapshot(self, *args, **kwargs):
            raise ResolverFailure('verification_required', 'private diagnostic')
    with pytest.raises(DouyinDownloadError, match='验证'):
        download_douyin(None, Resolver(), tmp_path,
                        SimpleNamespace(video_id='12345678', url='https://www.douyin.com/video/12345678'),
                        [], None, None)


def test_recovery_wait_can_be_cancelled():
    from app.media.douyin_download import wait_for_recovery
    with pytest.raises(ProcessCancelledError):
        wait_for_recovery(10, lambda: True)

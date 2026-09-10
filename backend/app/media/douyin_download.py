from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from app.media.process import (
    ProcessCancelledError,
    ProcessExecutionError,
    ProcessInactivityError,
    ProcessRunner,
    ProcessTimeoutError,
)
from app.platforms.base import VideoDescriptor
from app.platforms.cookies import sensitive_cookie_values, temporary_cookie_file
from app.platforms.douyin_recovery import wait_for_recovery
from app.platforms.download_info import temporary_download_info
from app.platforms.errors import ResolverFailure, UnsafeRedirectError
from app.platforms.runtime import YtDlpMetadataResolver, _classify_resolver_error


class DouyinDownloadError(RuntimeError):
    pass


_MESSAGES = {
    'verification_required': '抖音要求人工安全验证，请在平台页面完成验证后重试',
    'login_required': '抖音明确要求登录，请重新扫码并检查登录后重试',
    'access_denied': '抖音拒绝了视频请求（403），已尝试恢复；请确认视频可播放及平台验证状态',
    'session_refresh': '抖音要求更新访问会话，自动恢复未成功；请检查平台登录或验证状态',
    'rate_limited': '抖音请求过于频繁，请稍后再试',
    'not_found': '视频不存在、已删除或不可用',
    'timeout': '下载连接超时，自动恢复未成功，请检查网络后重试',
    'response': '抖音下载返回异常，请查看本地脱敏诊断记录',
}
_DOUYIN_MEDIA_TRUSTED_FAKE_IP_DOMAINS = (
    'douyinvod.com',
    '365yg.com',
    'amemv.com',
)


def _record(root: Path, video_id: str, attempt: int, stage: str, code: str) -> None:
    # Fixed fields only: no raw errors, Cookie values, headers or signed URLs.
    try:
        path = root / 'logs' / f'douyin-{video_id}.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = 'w' if path.exists() and path.stat().st_size > 65536 else 'a'
        with path.open(mode, encoding='utf-8') as stream:
            stream.write(json.dumps({'time': datetime.now(UTC).isoformat(),
                                     'video_id': video_id, 'attempt': attempt,
                                     'stage': stage, 'category': code}) + '\n')
    except OSError:
        pass  # A diagnostics failure must not interrupt media processing.


def download_douyin(
    runner: ProcessRunner, resolver: YtDlpMetadataResolver, root: Path,
    video: VideoDescriptor, arguments: Sequence[str], cancel: Callable[[], bool] | None,
    refresh_session: Callable[[], None] | None,
) -> None:
    for attempt in range(3):
        stage = 'metadata'
        try:
            if cancel and cancel():
                raise ProcessCancelledError('download cancelled')
            if attempt:
                wait_for_recovery((2, 5)[attempt - 1], cancel)
                if attempt == 1 and refresh_session is not None:
                    stage = 'session'
                    refresh_session()
                stage = 'metadata'
            snapshot = resolver.download_snapshot(video.url, refresh=attempt > 0,
                                                  cancel_requested=cancel)
            with (
                temporary_download_info(
                    root,
                    snapshot.payload,
                    video.video_id,
                    trusted_fake_ip_domains=_DOUYIN_MEDIA_TRUSTED_FAKE_IP_DOMAINS,
                ) as info_path,
                temporary_cookie_file(root, snapshot.cookies) as cookie_path,
            ):
                args = list(arguments)
                if cookie_path is not None:
                    args.extend(['--cookies', str(cookie_path)])
                args.extend(['--load-info-json', str(info_path)] if info_path else [video.url])
                stage = 'media'
                runner.run(args, stage=f'download media for {video.video_id}',
                           cancel_requested=cancel,
                           sensitive_values=[video.url, *sensitive_cookie_values(snapshot.cookies)],
                           timeout_seconds=7200.0, inactivity_timeout_seconds=120.0)
            _record(root, video.video_id, attempt + 1, stage, 'success')
            return
        except ProcessCancelledError:
            raise
        except UnsafeRedirectError:
            raise DouyinDownloadError('媒体地址不安全，已停止下载') from None
        except (ResolverFailure, ProcessExecutionError, ProcessTimeoutError,
                ProcessInactivityError) as error:
            if isinstance(error, ResolverFailure):
                code = error.code
            elif isinstance(error, ProcessExecutionError):
                code = _classify_resolver_error(error.stderr).code
            else:
                code = 'timeout'
            _record(root, video.video_id, attempt + 1, stage, code)
            if attempt == 2 or code not in {'access_denied', 'session_refresh', 'rate_limited', 'timeout'}:
                raise DouyinDownloadError(_MESSAGES.get(code, _MESSAGES['response'])) from None

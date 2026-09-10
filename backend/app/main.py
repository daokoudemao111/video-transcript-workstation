from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Literal, Protocol

import httpx
from fastapi import FastAPI, HTTPException, Query, Response
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.orm import Session, sessionmaker

from app import __version__
from app.asr.approval import UploadApprovalGate
from app.asr.errors import ASRError
from app.asr.volcengine import create_volcengine_engine
from app.collections.service import CollectionService
from app.core.config import Settings
from app.db.session import create_sqlite_engine
from app.db.types import Platform, TaskStatus
from app.engine_config import EngineRuntimeConfig
from app.optimization.client import (
    InvalidOptimizationResponse,
    OnlineOptimizationClient,
    OptimizationError,
)
from app.optimization.http_compat import provider_error_message, should_fallback
from app.optimization.service import TranscriptOptimizationService
from app.optimization.types import OptimizationResult
from app.pipeline.assembly import DefaultPipelineComponentsFactory
from app.pipeline.readiness import PipelineReadiness
from app.pipeline.repository import PipelineRepository
from app.pipeline.service import TranscriptionPipeline
from app.platforms.base import ShortLinkResolver
from app.platforms.bilibili import BilibiliAdapter, BilibiliCollectionProvider
from app.platforms.douyin import DouyinAdapter, DouyinCollectionProvider
from app.platforms.errors import PlatformError, platform_error_message
from app.platforms.security import resolve_public_short_url
from app.platforms.session import (
    PlatformSessionManager,
    PlaywrightBrowserSessionBackend,
)
from app.tasks.catalog import VideoImportService
from app.tasks.controller import TaskController, TaskExecutor
from app.tasks.deletion import (
    TaskDeleteConflictError,
    TaskDeletionError,
    TaskDeletionService,
)
from app.tasks.executor import LocalTaskExecutor
from app.tasks.repository import TaskNotFoundError, TaskRepository
from app.tasks.state_machine import InvalidTaskTransition
from app.transcripts.errors import (
    TranscriptNotFoundError,
    TranscriptPersistenceError,
    TranscriptValidationError,
)
from app.transcripts.repository import TranscriptRepository


class OptimizedTranscriptRequest(BaseModel):
    text: str = Field(max_length=2_000_000, strict=True)


class VolcengineConnectionTestRequest(BaseModel):
    provider: Literal["volcengine"]
    app_id: str
    access_token: SecretStr
    resource_id: Literal["volc.seedasr.auc"]
    confirm_charge: bool


class LLMConnectionTestRequest(BaseModel):
    base_url: str
    model: str
    api_key: SecretStr


LLM_CONNECTION_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["result"],
    "properties": {"result": {"type": "string", "minLength": 1}},
}


def _parse_llm_connection_result(content: str) -> str:
    def reject_duplicate_keys(
        pairs: list[tuple[str, object]],
    ) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    try:
        payload = json.loads(content, object_pairs_hook=reject_duplicate_keys)
    except (json.JSONDecodeError, TypeError, ValueError):
        raise InvalidOptimizationResponse("文稿优化服务返回了无效结果") from None
    if (
        not isinstance(payload, dict)
        or set(payload) != {"result"}
        or not isinstance(payload["result"], str)
        or not payload["result"].strip()
    ):
        raise InvalidOptimizationResponse("文稿优化服务返回了无效结果")
    return payload["result"]


class TranscriptOptimizer(Protocol):
    def generate(self, task_id: int) -> OptimizationResult: ...


def create_app(
    project_root: Path | None = None,
    app_settings: Settings | None = None,
    short_link_resolver: ShortLinkResolver = resolve_public_short_url,
    task_executor: TaskExecutor | None = None,
    session_manager: PlatformSessionManager | None = None,
    collection_service: CollectionService | None = None,
    engine_config: EngineRuntimeConfig | None = None,
    enforce_runtime_drive: bool = True,
    desktop_mode: bool = False,
    volcengine_client: httpx.Client | None = None,
    llm_test_client: httpx.Client | None = None,
    transcript_optimizer: TranscriptOptimizer | None = None,
) -> FastAPI:
    if project_root is not None and app_settings is not None:
        raise ValueError("project_root and app_settings cannot be provided together")
    settings = app_settings or (
        Settings(project_root=project_root) if project_root else Settings()
    )
    engine = create_sqlite_engine(settings.database_path)
    factory = sessionmaker(engine, expire_on_commit=False, class_=Session)
    repository = TaskRepository(factory)
    deletion_service = TaskDeletionService(factory, settings.runtime_root)
    transcript_repository = TranscriptRepository(factory)
    owns_optimization_client = False
    optimization_client: httpx.Client | None = None
    optimizer = transcript_optimizer
    if optimizer is None and engine_config is not None and engine_config.llm.mode == "api":
        optimization_client = httpx.Client()
        owns_optimization_client = True
        optimizer = TranscriptOptimizationService(
            transcript_repository,
            OnlineOptimizationClient(engine_config.llm, optimization_client),
        )
    owns_session_manager = session_manager is None
    platform_sessions = session_manager or PlatformSessionManager(
        settings.runtime_root,
        backend=PlaywrightBrowserSessionBackend(),
    )
    import_service = VideoImportService(
        factory,
        [
            BilibiliAdapter(short_link_resolver=short_link_resolver),
            DouyinAdapter(short_link_resolver=short_link_resolver),
        ],
    )
    collections = collection_service or CollectionService(
        {
            Platform.BILIBILI: BilibiliCollectionProvider(
                lambda: platform_sessions.cookies(Platform.BILIBILI)
            ),
            Platform.DOUYIN: DouyinCollectionProvider(
                lambda: platform_sessions.open_page(
                    Platform.DOUYIN, DouyinCollectionProvider.COLLECTION_URL
                ),
                page_runner=lambda action: platform_sessions.run_page(
                    Platform.DOUYIN, DouyinCollectionProvider.COLLECTION_URL, action
                ),
            ),
        },
        import_service,
    )
    pipeline_factory = DefaultPipelineComponentsFactory(
        settings,
        factory,
        short_link_resolver=short_link_resolver,
        cookie_provider=platform_sessions.cookies,
        engine_config=engine_config,
        refresh_douyin_session=lambda: platform_sessions.refresh_douyin_session(),
    )
    readiness = PipelineReadiness(
        settings,
        engine_config=engine_config,
        enforce_runtime_drive=enforce_runtime_drive,
    )
    pipeline = TranscriptionPipeline(
        PipelineRepository(factory, settings.runtime_root),
        readiness,
        pipeline_factory,
    )
    owns_executor = task_executor is None
    executor = task_executor or LocalTaskExecutor(
        repository,
        pipeline,
        max_workers=settings.task_max_workers,
    )
    controller = TaskController(repository, executor)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.task_repository = repository
        application.state.video_import_service = import_service
        application.state.recovered_task_count = repository.recover_processing()
        try:
            yield
        finally:
            if owns_executor:
                executor.shutdown(wait=True)
            if owns_session_manager:
                platform_sessions.close()
            if owns_optimization_client and optimization_client is not None:
                optimization_client.close()
            engine.dispose()

    app = FastAPI(
        title="视频文字稿工作台", version=__version__, lifespan=lifespan
    )
    app.state.settings = settings
    app.state.video_import_service = import_service
    app.state.task_repository = repository
    app.state.task_deletion_service = deletion_service
    app.state.task_executor = executor
    app.state.task_controller = controller
    app.state.transcript_repository = transcript_repository
    app.state.platform_sessions = platform_sessions
    app.state.collection_service = collections
    app.state.pipeline_readiness = readiness

    def parse_platform(value: str) -> Platform:
        try:
            return Platform(value)
        except ValueError as error:
            raise HTTPException(status_code=404, detail="unknown platform") from error

    @app.get("/api/platform-sessions")
    def list_platform_sessions() -> dict[str, object]:
        return {
            "items": [
                {"platform": platform.value, "status": platform_sessions.status(platform).value}
                for platform in Platform
            ]
        }

    @app.post("/api/platform-sessions/{platform}/login", status_code=202)
    def start_platform_login(platform: str) -> dict[str, str]:
        selected = parse_platform(platform)
        try:
            platform_sessions.login(selected)
        except Exception as error:
            raise HTTPException(status_code=503, detail="无法打开平台登录窗口，请检查浏览器组件") from error
        return {"platform": selected.value, "status": platform_sessions.status(selected).value}

    def qr_login_body(platform: Platform, result: object) -> dict[str, object]:
        return {
            "platform": platform.value,
            "status": result.status.value,
            "qr_image": result.qr_image,
            "message": result.message,
        }

    @app.post("/api/platform-sessions/{platform}/qr-login", status_code=201)
    def start_platform_qr_login(platform: str) -> dict[str, object]:
        selected = parse_platform(platform)
        try:
            result = platform_sessions.start_qr_login(selected)
        except Exception as error:
            raise HTTPException(
                status_code=503,
                detail="暂时无法生成登录二维码，请稍后重试",
            ) from error
        return qr_login_body(selected, result)

    @app.get("/api/platform-sessions/{platform}/qr-login")
    def poll_platform_qr_login(platform: str) -> dict[str, object]:
        selected = parse_platform(platform)
        try:
            result = platform_sessions.poll_qr_login(selected)
        except Exception as error:
            raise HTTPException(status_code=503, detail="无法检查扫码状态，请重试") from error
        return qr_login_body(selected, result)

    @app.delete("/api/platform-sessions/{platform}/qr-login", status_code=204)
    def cancel_platform_qr_login(platform: str) -> Response:
        selected = parse_platform(platform)
        try:
            platform_sessions.cancel_qr_login(selected)
        except Exception as error:
            raise HTTPException(status_code=503, detail="无法关闭扫码登录") from error
        return Response(status_code=204)

    @app.delete("/api/platform-sessions/{platform}", status_code=204)
    def logout_platform_session(platform: str) -> Response:
        selected = parse_platform(platform)
        try:
            platform_sessions.logout(selected)
        except Exception as error:
            raise HTTPException(status_code=503, detail="退出登录失败，请稍后重试") from error
        return Response(status_code=204)

    @app.post("/api/platform-sessions/{platform}/check")
    def check_platform_session(platform: str) -> dict[str, str]:
        selected = parse_platform(platform)
        try:
            status = platform_sessions.check(selected)
        except Exception as error:
            raise HTTPException(status_code=503, detail="无法检查平台登录状态，请重试") from error
        message_reader = getattr(platform_sessions, "check_message", None)
        result = {"platform": selected.value, "status": status.value}
        if callable(message_reader):
            result["message"] = message_reader(selected)
        return result

    def require_collection_service() -> CollectionService:
        return collections

    @app.get("/api/platforms/{platform}/collections")
    def list_collections(platform: str) -> dict[str, object]:
        selected = parse_platform(platform)
        try:
            items = require_collection_service().list_collections(selected)
        except PlatformError as error:
            raise HTTPException(status_code=401, detail=platform_error_message(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {
            "items": [
                {
                    "platform": item.platform.value,
                    "collection_id": item.collection_id,
                    "name": item.name,
                    "count": item.count,
                }
                for item in items
            ]
        }

    @app.get("/api/platforms/{platform}/collections/{collection_id}/videos")
    def list_collection_videos(
        platform: str,
        collection_id: str,
        page: int = 1,
        page_size: int = 10,
    ) -> dict[str, object]:
        selected = parse_platform(platform)
        try:
            items = require_collection_service().list_videos(
                selected, collection_id, page=page, page_size=page_size
            )
        except PlatformError as error:
            raise HTTPException(status_code=401, detail=platform_error_message(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {
            "items": [
                {
                    "platform": item.platform.value,
                    "video_id": item.video_id,
                    "title": item.title,
                    "url": item.url,
                    "cover_url": item.cover_url,
                    "duration_seconds": item.duration_seconds,
                    "author": item.author,
                }
                for item in items
            ],
            "page": page,
            "page_size": page_size,
        }

    @app.post("/api/collections/import")
    def import_collection_videos(payload: dict[str, object]) -> dict[str, object]:
        selected = parse_platform(str(payload.get("platform") or ""))
        raw_videos = payload.get("videos")
        if not isinstance(raw_videos, list):
            raise HTTPException(status_code=400, detail="videos must be a list")
        from app.platforms.collections import CollectionVideo

        videos: list[CollectionVideo] = []
        for raw in raw_videos:
            if not isinstance(raw, dict):
                raise HTTPException(status_code=400, detail="video items must be objects")
            try:
                videos.append(
                    CollectionVideo(
                        selected,
                        str(raw["video_id"]),
                        str(raw["title"]),
                        str(raw["url"]),
                        str(raw["cover_url"]) if raw.get("cover_url") else None,
                        float(raw["duration_seconds"])
                        if raw.get("duration_seconds") is not None
                        else None,
                        str(raw["author"]) if raw.get("author") else None,
                    )
                )
            except (KeyError, TypeError, ValueError) as error:
                raise HTTPException(status_code=400, detail="video item is invalid") from error
        try:
            result = require_collection_service().import_videos(selected, videos)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {
            "created": [item.video_id for item in result.created],
            "existing": [item.video_id for item in result.existing],
        }

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "version": __version__,
            "database": "ready" if settings.database_path.exists() else "not-initialized",
            "runtime_root": str(settings.runtime_root),
        }

    @app.post("/api/desktop/asr/test-connection")
    def test_volcengine_connection(
        payload: VolcengineConnectionTestRequest,
    ) -> dict[str, object]:
        if not desktop_mode:
            raise HTTPException(status_code=404, detail="接口不存在")
        if not payload.confirm_charge:
            raise HTTPException(
                status_code=400,
                detail="测试连接会产生一次很小的语音识别调用，请先确认",
            )
        audio_path = Path(__file__).parent / "asr" / "assets" / "connection-test.wav"
        try:
            audio = audio_path.read_bytes()
            gate = UploadApprovalGate()
            client = volcengine_client or httpx.Client()
            provider = create_volcengine_engine(
                settings.runtime_root,
                payload.app_id,
                payload.access_token,
                payload.resource_id,
                gate,
                client,
            )
            approval_id = gate.issue(
                task_id=0,
                audio_checksum=hashlib.sha256(audio).hexdigest(),
                base_url=provider.config.submit_endpoint,
                model_name=payload.resource_id,
                approved=True,
            )
            result = provider.transcribe_bytes(
                task_id=0,
                audio=audio,
                upload_approval_id=approval_id,
            )
        except ASRError as error:
            raise HTTPException(status_code=502, detail=str(error)) from None
        except OSError:
            raise HTTPException(
                status_code=502,
                detail="无法读取内置测试音频，请重新安装软件",
            ) from None
        return {"ok": True, "text": result.full_text}

    @app.post("/api/desktop/llm/test-connection")
    def test_llm_connection(payload: LLMConnectionTestRequest) -> dict[str, object]:
        if not desktop_mode:
            raise HTTPException(status_code=404, detail="接口不存在")
        base_url = payload.base_url.rstrip("/")
        client = llm_test_client or httpx.Client()
        headers = {"Authorization": f"Bearer {payload.api_key.get_secret_value()}"}
        used_chat_completions = False
        try:
            response = client.post(
                f"{base_url}/responses",
                headers=headers,
                json={
                    "model": payload.model,
                    "input": "请返回一个只包含 result 字段的 JSON 对象，result 必须是非空字符串。",
                    "text": {
                        "format": {
                            "type": "json_schema",
                            "name": "connection_test",
                            "strict": True,
                            "schema": LLM_CONNECTION_SCHEMA,
                        }
                    },
                },
                timeout=30.0,
            )
            if should_fallback(response.status_code):
                used_chat_completions = True
                response = client.post(
                    f"{base_url}/chat/completions",
                    headers=headers,
                    json={
                        "model": payload.model,
                        "messages": [
                            {
                                "role": "user",
                                "content": (
                                    "请返回一个只包含 result 字段的 JSON 对象，"
                                    "result 必须是非空字符串。"
                                ),
                            }
                        ],
                        "response_format": {"type": "json_object"},
                        "max_tokens": 32,
                    },
                    timeout=30.0,
                )
        except httpx.HTTPError:
            raise HTTPException(status_code=502, detail="无法连接文稿优化服务") from None
        if response.is_success:
            try:
                content = (
                    OnlineOptimizationClient._chat_content(response)
                    if used_chat_completions
                    else OnlineOptimizationClient._responses_content(response)
                )
                _parse_llm_connection_result(content)
            except OptimizationError as error:
                raise HTTPException(status_code=502, detail=str(error)) from None
            return {"ok": True, "text": f"测试连接成功，模型 {payload.model} 可用"}
        raise HTTPException(
            status_code=502,
            detail=provider_error_message(response, payload.api_key.get_secret_value()),
        )

    @app.post("/api/videos/import")
    def import_videos(payload: dict[str, object]) -> dict[str, object]:
        raw_urls = payload.get("urls")
        if not isinstance(raw_urls, list) or not all(isinstance(item, str) for item in raw_urls):
            raise HTTPException(status_code=400, detail="urls must be a list of strings")
        try:
            descriptors = app.state.video_import_service.import_urls(raw_urls)
        except PlatformError as error:
            raise HTTPException(
                status_code=400, detail=platform_error_message(error)
            ) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {
            "items": [
                {
                    "platform": item.platform.value,
                    "video_id": item.video_id,
                    "url": item.url,
                    "title": item.title,
                    "author": item.author,
                    "cover_url": item.cover_url,
                    "duration_seconds": item.duration_seconds,
                }
                for item in descriptors
            ]
        }

    def task_body(task: object) -> dict[str, object]:
        return {
            "id": task.id,
            "status": task.status.value,
            "progress": task.progress,
            "current_stage": task.current_stage,
            "error_message": task.error_message,
            "retry_count": task.retry_count,
        }

    @app.get("/api/tasks")
    def list_tasks(
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=10, ge=1, le=100),
        status: TaskStatus | None = None,
        query: str | None = Query(default=None, max_length=500),
    ) -> dict[str, object]:
        result = repository.list_page(
            page=page,
            page_size=page_size,
            status=status,
            query=query,
        )
        return {
            "items": [
                {
                    **task_body(item.task),
                    "video_id": item.video.platform_video_id,
                    "platform": item.video.platform.value,
                    "title": item.video.title,
                    "author": item.video.author,
                    "cover_url": item.video.cover_url,
                }
                for item in result.items
            ],
            "page": result.page,
            "page_size": result.page_size,
            "total": result.total,
            "total_pages": result.total_pages,
        }

    @app.delete("/api/tasks/{task_id}", status_code=204)
    def delete_task(task_id: int) -> Response:
        try:
            stopper = getattr(executor, "stop_for_deletion", None)
            deletion_service.delete(task_id, stop_processing=stopper)
        except TaskNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except TaskDeleteConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except TaskDeletionError as error:
            raise HTTPException(status_code=500, detail=str(error)) from error
        return Response(status_code=204)

    def apply_command(task_id: int, command_name: str) -> dict[str, object]:
        try:
            action = getattr(controller, command_name)
            action(task_id)
        except TaskNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except InvalidTaskTransition as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {"accepted": True, "task_id": task_id}

    @app.post("/api/tasks/{task_id}/start", status_code=202)
    def start_task(task_id: int) -> dict[str, object]:
        return apply_command(task_id, "start")

    @app.post("/api/tasks/{task_id}/pause", status_code=202)
    def pause_task(task_id: int) -> dict[str, object]:
        return apply_command(task_id, "pause")

    @app.post("/api/tasks/{task_id}/cancel", status_code=202)
    def cancel_task(task_id: int) -> dict[str, object]:
        return apply_command(task_id, "cancel")

    @app.post("/api/tasks/{task_id}/retry", status_code=202)
    def retry_task(task_id: int) -> dict[str, object]:
        return apply_command(task_id, "retry")

    @app.post("/api/task-batches/{command_name}", status_code=202)
    def batch_command(command_name: str, ids: str) -> dict[str, object]:
        if command_name not in {"start", "pause", "cancel"}:
            raise HTTPException(status_code=404, detail="unknown batch command")
        try:
            task_ids = [int(value) for value in ids.split(",") if value.strip()]
        except ValueError as error:
            raise HTTPException(status_code=400, detail="ids must contain integers") from error
        succeeded: list[int] = []
        failed: list[dict[str, object]] = []
        for task_id in task_ids:
            try:
                action = getattr(controller, command_name)
                action(task_id)
                succeeded.append(task_id)
            except (TaskNotFoundError, InvalidTaskTransition) as error:
                failed.append({"id": task_id, "error": str(error)})
        return {"succeeded": succeeded, "failed": failed}

    @app.get("/api/tasks/{task_id}/transcript")
    def transcript_detail(task_id: int) -> dict[str, object]:
        try:
            detail = transcript_repository.get_detail(task_id)
        except TranscriptNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except TranscriptPersistenceError as error:
            raise HTTPException(status_code=500, detail=str(error)) from error
        return asdict(detail)

    @app.put("/api/tasks/{task_id}/transcript/optimized")
    def save_optimized(
        task_id: int, payload: OptimizedTranscriptRequest
    ) -> dict[str, object]:
        try:
            text = transcript_repository.save_optimized(task_id, payload.text)
        except TranscriptNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except TranscriptValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except TranscriptPersistenceError as error:
            raise HTTPException(status_code=500, detail=str(error)) from error
        return {"text": text}

    @app.post("/api/tasks/{task_id}/transcript/optimize")
    def generate_optimized(task_id: int) -> dict[str, object]:
        if optimizer is None:
            raise HTTPException(status_code=409, detail="文稿优化在线 API 尚未配置")
        try:
            result = optimizer.generate(task_id)
        except TranscriptNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except OptimizationError as error:
            status_code = 409 if str(error) == "该任务尚无可优化的 ASR 结果" else 502
            raise HTTPException(status_code=status_code, detail=str(error)) from error
        except (TranscriptValidationError, TranscriptPersistenceError) as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return asdict(result)

    return app

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    ASRSegment,
    SubtitleSegment,
    SubtitleSource,
    Transcript,
    TranscriptConflict,
    TranscriptionTask,
    TranscriptSegment,
    Video,
)
from app.optimization.types import (
    OptimizationResult,
    parse_optimization,
    serialize_optimization,
)
from app.transcripts.errors import (
    TranscriptNotFoundError,
    TranscriptPersistenceError,
    TranscriptValidationError,
)
from app.transcripts.types import (
    FusedTranscriptView,
    OptimizedTranscriptView,
    TimelineSegmentView,
    TranscriptConflictView,
    TranscriptDetail,
    TranscriptView,
)

_SENSITIVE_KEY_PARTS = ("key", "token", "secret", "authorization", "cookie")


@dataclass(frozen=True, slots=True)
class OptimizationSource:
    task_id: int
    asr_text: str | None
    segments: tuple[TimelineSegmentView, ...]


class TranscriptRepository:
    MAX_OPTIMIZED_LENGTH = 2_000_000

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def get_detail(self, task_id: int) -> TranscriptDetail:
        try:
            with self._session_factory() as session:
                task_video = session.execute(
                    select(TranscriptionTask, Video)
                    .join(Video, Video.id == TranscriptionTask.video_id)
                    .where(TranscriptionTask.id == task_id)
                ).one_or_none()
                if task_video is None:
                    raise TranscriptNotFoundError(f"任务 {task_id} 不存在")
                task, video = task_video
                source = session.scalar(
                    select(SubtitleSource)
                    .where(SubtitleSource.video_id == video.id)
                    .order_by(desc(SubtitleSource.id))
                    .limit(1)
                )
                platform_segments = self._platform_segments(session, source)
                asr_segments = self._asr_segments(session, video.id)
                transcript = session.scalar(
                    select(Transcript)
                    .where(Transcript.video_id == video.id)
                    .order_by(desc(Transcript.id))
                    .limit(1)
                )
                fused_segments = self._fused_segments(session, transcript)
                conflicts = self._conflicts(session, transcript)
                asr_text = transcript.asr_text if transcript is not None else None
                fused_text = transcript.fused_text if transcript is not None else None
                optimized_result, optimized_legacy = parse_optimization(
                    transcript.optimized_text if transcript is not None else None
                )
                return TranscriptDetail(
                    task_id=task.id,
                    video_id=video.platform_video_id,
                    platform=self._view(
                        self._join_text(platform_segments),
                        platform_segments,
                        "尚未读取到平台字幕",
                    ),
                    asr=self._view(asr_text, asr_segments, "尚未完成完整音频识别"),
                    fused=FusedTranscriptView(
                        text=fused_text,
                        segments=fused_segments,
                        conflicts=conflicts,
                        available=bool(fused_text or fused_segments),
                        empty_message="尚未生成融合原始稿",
                    ),
                    optimized=OptimizedTranscriptView(
                        summary=(
                            optimized_result.summary
                            if optimized_result is not None and not optimized_legacy
                            else None
                        ),
                        chapters=(
                            optimized_result.chapters if optimized_result is not None else ()
                        ),
                        article=(
                            optimized_result.article if optimized_result is not None else None
                        ),
                        available=optimized_result is not None,
                        legacy=optimized_legacy,
                    ),
                    language=transcript.language if transcript is not None else None,
                    model_info=self._safe_model_info(
                        transcript.model_info if transcript is not None else None
                    ),
                )
        except TranscriptNotFoundError:
            raise
        except SQLAlchemyError:
            raise TranscriptPersistenceError("读取文字稿失败") from None

    def get_optimization_source(self, task_id: int) -> OptimizationSource:
        try:
            with self._session_factory() as session:
                task = session.get(TranscriptionTask, task_id)
                if task is None:
                    raise TranscriptNotFoundError(f"任务 {task_id} 不存在")
                transcript = session.scalar(
                    select(Transcript)
                    .where(Transcript.video_id == task.video_id)
                    .order_by(desc(Transcript.id))
                    .limit(1)
                )
                return OptimizationSource(
                    task_id=task.id,
                    asr_text=transcript.asr_text if transcript is not None else None,
                    segments=self._asr_segments(session, task.video_id),
                )
        except TranscriptNotFoundError:
            raise
        except SQLAlchemyError:
            raise TranscriptPersistenceError("读取待优化 ASR 结果失败") from None

    def save_optimized(self, task_id: int, text: str) -> str | None:
        if not isinstance(text, str):
            raise TranscriptValidationError("优化稿必须是文字")
        if len(text) > self.MAX_OPTIMIZED_LENGTH:
            raise TranscriptValidationError("优化稿不能超过 2000000 个字符")
        normalized = text.strip() or None
        try:
            with self._session_factory.begin() as session:
                task = session.get(TranscriptionTask, task_id)
                if task is None:
                    raise TranscriptNotFoundError(f"任务 {task_id} 不存在")
                transcript = session.scalar(
                    select(Transcript)
                    .where(Transcript.video_id == task.video_id)
                    .order_by(desc(Transcript.id))
                    .limit(1)
                )
                if transcript is None:
                    if normalized is None:
                        return None
                    transcript = Transcript(video_id=task.video_id)
                    session.add(transcript)
                transcript.optimized_text = normalized
                session.flush()
                return normalized
        except (TranscriptNotFoundError, TranscriptValidationError):
            raise
        except SQLAlchemyError:
            raise TranscriptPersistenceError("保存优化稿失败，旧内容已保留") from None

    def save_optimization(self, task_id: int, result: OptimizationResult) -> OptimizationResult:
        try:
            encoded = serialize_optimization(result)
        except (TypeError, ValueError) as error:
            raise TranscriptValidationError(str(error)) from None
        try:
            with self._session_factory.begin() as session:
                task = session.get(TranscriptionTask, task_id)
                if task is None:
                    raise TranscriptNotFoundError(f"任务 {task_id} 不存在")
                transcript = session.scalar(
                    select(Transcript)
                    .where(Transcript.video_id == task.video_id)
                    .order_by(desc(Transcript.id))
                    .limit(1)
                )
                if transcript is None:
                    transcript = Transcript(video_id=task.video_id)
                    session.add(transcript)
                transcript.optimized_text = encoded
                session.flush()
                return result
        except TranscriptNotFoundError:
            raise
        except SQLAlchemyError:
            raise TranscriptPersistenceError("保存优化稿失败，旧内容已保留") from None

    @staticmethod
    def _platform_segments(
        session: Session, source: SubtitleSource | None
    ) -> tuple[TimelineSegmentView, ...]:
        if source is None:
            return ()
        rows = session.scalars(
            select(SubtitleSegment)
            .where(SubtitleSegment.source_id == source.id)
            .order_by(SubtitleSegment.start_ms, SubtitleSegment.end_ms, SubtitleSegment.id)
        )
        return tuple(
            TimelineSegmentView(row.start_ms, row.end_ms, row.text, row.confidence, "platform")
            for row in rows
        )

    @staticmethod
    def _asr_segments(session: Session, video_id: int) -> tuple[TimelineSegmentView, ...]:
        rows = session.scalars(
            select(ASRSegment)
            .where(ASRSegment.video_id == video_id)
            .order_by(ASRSegment.start_ms, ASRSegment.end_ms, ASRSegment.id)
        )
        return tuple(
            TimelineSegmentView(row.start_ms, row.end_ms, row.text, row.confidence, "asr")
            for row in rows
        )

    @staticmethod
    def _fused_segments(
        session: Session, transcript: Transcript | None
    ) -> tuple[TimelineSegmentView, ...]:
        if transcript is None:
            return ()
        rows = session.scalars(
            select(TranscriptSegment)
            .where(TranscriptSegment.transcript_id == transcript.id)
            .order_by(
                TranscriptSegment.start_ms,
                TranscriptSegment.end_ms,
                TranscriptSegment.id,
            )
        )
        return tuple(
            TimelineSegmentView(
                row.start_ms,
                row.end_ms,
                row.text,
                row.confidence,
                row.source,
                row.has_conflict,
            )
            for row in rows
        )

    @staticmethod
    def _conflicts(
        session: Session, transcript: Transcript | None
    ) -> tuple[TranscriptConflictView, ...]:
        if transcript is None:
            return ()
        rows = session.scalars(
            select(TranscriptConflict)
            .where(TranscriptConflict.transcript_id == transcript.id)
            .order_by(
                TranscriptConflict.start_ms,
                TranscriptConflict.end_ms,
                TranscriptConflict.id,
            )
        )
        return tuple(
            TranscriptConflictView(
                id=row.id,
                start_ms=row.start_ms,
                end_ms=row.end_ms,
                platform_text=row.platform_text,
                asr_text=row.asr_text,
                selected_text=row.selected_text,
                reason=row.reason,
                status=row.status.value,
            )
            for row in rows
        )

    @staticmethod
    def _view(
        text: str | None,
        segments: tuple[TimelineSegmentView, ...],
        empty_message: str,
    ) -> TranscriptView:
        return TranscriptView(text, segments, bool(text or segments), empty_message)

    @staticmethod
    def _join_text(segments: tuple[TimelineSegmentView, ...]) -> str | None:
        return "\n".join(item.text for item in segments) or None

    @classmethod
    def _safe_model_info(cls, raw_value: str | None) -> dict[str, Any]:
        if raw_value is None:
            return {}
        try:
            value = json.loads(raw_value)
        except (TypeError, json.JSONDecodeError):
            return {}
        if not isinstance(value, dict):
            return {}
        return cls._sanitize_mapping(value)

    @classmethod
    def _sanitize_mapping(cls, value: dict[str, Any]) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str) or any(
                part in key.casefold() for part in _SENSITIVE_KEY_PARTS
            ):
                continue
            if isinstance(item, dict):
                clean[key] = cls._sanitize_mapping(item)
            elif isinstance(item, list):
                clean[key] = [cls._sanitize_value(entry) for entry in item]
            elif isinstance(item, (str, int, float, bool, type(None))):
                clean[key] = item
        return clean

    @classmethod
    def _sanitize_value(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return cls._sanitize_mapping(value)
        if isinstance(value, list):
            return [cls._sanitize_value(item) for item in value]
        return value if isinstance(value, (str, int, float, bool, type(None))) else None

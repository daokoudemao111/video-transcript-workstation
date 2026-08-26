from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy import delete, desc, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    ASRSegment,
    SubtitleSegment,
    SubtitleSource,
    Transcript,
    TranscriptConflict,
    TranscriptSegment,
    Video,
)
from app.db.types import ConflictStatus
from app.fusion.errors import FusionPersistenceError
from app.fusion.types import FusionResult, FusionSegmentInput, SegmentSource


@dataclass(frozen=True, slots=True)
class FusionInput:
    platform_segments: tuple[FusionSegmentInput, ...]
    asr_segments: tuple[FusionSegmentInput, ...]


class FusionRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def load_input(self, video_id: int) -> FusionInput:
        try:
            with self._session_factory() as session:
                if session.get(Video, video_id) is None:
                    raise FusionPersistenceError("视频不存在，无法生成融合稿")
                source = session.scalar(
                    select(SubtitleSource)
                    .where(SubtitleSource.video_id == video_id)
                    .order_by(desc(SubtitleSource.id))
                    .limit(1)
                )
                subtitle_rows = (
                    ()
                    if source is None
                    else tuple(
                        session.scalars(
                            select(SubtitleSegment)
                            .where(SubtitleSegment.source_id == source.id)
                            .order_by(
                                SubtitleSegment.start_ms,
                                SubtitleSegment.end_ms,
                                SubtitleSegment.id,
                            )
                        )
                    )
                )
                asr_rows = tuple(
                    session.scalars(
                        select(ASRSegment)
                        .where(ASRSegment.video_id == video_id)
                        .order_by(
                            ASRSegment.start_ms,
                            ASRSegment.end_ms,
                            ASRSegment.id,
                        )
                    )
                )
                if not asr_rows:
                    raise FusionPersistenceError(
                        "该视频没有完整音频识别结果，暂时不能生成融合稿"
                    )
                return FusionInput(
                    platform_segments=tuple(
                        FusionSegmentInput(
                            start_ms=row.start_ms,
                            end_ms=row.end_ms,
                            text=row.text,
                            source=SegmentSource.PLATFORM,
                            confidence=row.confidence,
                        )
                        for row in subtitle_rows
                    ),
                    asr_segments=tuple(
                        FusionSegmentInput(
                            start_ms=row.start_ms,
                            end_ms=row.end_ms,
                            text=row.text,
                            source=SegmentSource.ASR,
                            confidence=row.confidence,
                        )
                        for row in asr_rows
                    ),
                )
        except FusionPersistenceError:
            raise
        except SQLAlchemyError:
            raise FusionPersistenceError("读取字幕和识别结果失败") from None

    def replace_result(self, video_id: int, result: FusionResult) -> Transcript:
        try:
            with self._session_factory.begin() as session:
                if session.get(Video, video_id) is None:
                    raise FusionPersistenceError("视频不存在，无法保存融合稿")
                transcript = session.scalar(
                    select(Transcript)
                    .where(Transcript.video_id == video_id)
                    .order_by(desc(Transcript.id))
                    .limit(1)
                )
                if transcript is None:
                    transcript = Transcript(video_id=video_id)
                    session.add(transcript)
                    session.flush()

                session.execute(
                    delete(TranscriptSegment).where(
                        TranscriptSegment.transcript_id == transcript.id
                    )
                )
                session.execute(
                    delete(TranscriptConflict).where(
                        TranscriptConflict.transcript_id == transcript.id
                    )
                )
                session.add_all(
                    TranscriptSegment(
                        transcript_id=transcript.id,
                        start_ms=segment.start_ms,
                        end_ms=segment.end_ms,
                        text=segment.text,
                        source=segment.source.value,
                        confidence=segment.confidence,
                        has_conflict=segment.has_conflict,
                    )
                    for segment in result.segments
                )
                session.add_all(
                    TranscriptConflict(
                        transcript_id=transcript.id,
                        start_ms=conflict.start_ms,
                        end_ms=conflict.end_ms,
                        platform_text=conflict.platform_text,
                        asr_text=conflict.asr_text,
                        selected_text=None,
                        reason=conflict.reason.value,
                        status=ConflictStatus.PENDING,
                    )
                    for conflict in result.conflicts
                )
                transcript.fused_text = result.fused_text
                model_info = self._model_info_object(transcript.model_info)
                model_info["fusion"] = dict(result.algorithm_info)
                transcript.model_info = json.dumps(
                    model_info, ensure_ascii=True, sort_keys=True
                )
                session.flush()
                return transcript
        except FusionPersistenceError:
            raise
        except SQLAlchemyError:
            raise FusionPersistenceError("保存融合稿失败，旧结果已保留") from None

    @staticmethod
    def _model_info_object(raw_value: str | None) -> dict[str, object]:
        if raw_value is None:
            return {}
        try:
            value = json.loads(raw_value)
        except (TypeError, json.JSONDecodeError):
            return {}
        return value if isinstance(value, dict) else {}

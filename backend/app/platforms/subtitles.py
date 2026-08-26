from __future__ import annotations

import math

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import SubtitleSegment, SubtitleSource, Video
from app.platforms.base import SubtitleDocument, SubtitleSegmentData


class SubtitlePersistenceError(RuntimeError):
    pass


class SubtitleRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def capture(
        self, video_id: int, document: SubtitleDocument | None
    ) -> SubtitleSource:
        try:
            with self._session_factory.begin() as session:
                if session.get(Video, video_id) is None:
                    raise SubtitlePersistenceError(
                        "视频不存在，无法保存平台字幕"
                    )
                normalized = tuple(
                    self._normalize_segment(index, item)
                    for index, item in enumerate(
                        document.segments if document is not None else (), start=1
                    )
                )
                source = SubtitleSource(
                    video_id=video_id,
                    source_type=(
                        document.source_kind.strip() if document is not None else "none"
                    ),
                    language=(
                        document.language.strip() or None
                        if document is not None
                        else None
                    ),
                    raw_content=None,
                )
                session.add(source)
                session.flush()
                session.add_all(
                    SubtitleSegment(
                        source_id=source.id,
                        start_ms=start_ms,
                        end_ms=end_ms,
                        text=text,
                        confidence=confidence,
                    )
                    for start_ms, end_ms, text, confidence in normalized
                )
                session.flush()
                return source
        except SubtitlePersistenceError:
            raise
        except SQLAlchemyError:
            raise SubtitlePersistenceError(
                "保存平台字幕失败，旧字幕已保留"
            ) from None

    @staticmethod
    def _normalize_segment(
        index: int, segment: SubtitleSegmentData
    ) -> tuple[int, int, str, float | None]:
        confidence = segment.confidence
        valid_confidence = confidence is None or (
            not isinstance(confidence, bool)
            and isinstance(confidence, (int, float))
            and math.isfinite(confidence)
            and 0.0 <= confidence <= 1.0
        )
        valid_times = (
            not isinstance(segment.start_seconds, bool)
            and not isinstance(segment.end_seconds, bool)
            and isinstance(segment.start_seconds, (int, float))
            and isinstance(segment.end_seconds, (int, float))
            and math.isfinite(segment.start_seconds)
            and math.isfinite(segment.end_seconds)
        )
        start_ms = round(segment.start_seconds * 1000) if valid_times else -1
        end_ms = round(segment.end_seconds * 1000) if valid_times else -1
        text = segment.text.strip()
        if (
            not valid_times
            or start_ms < 0
            or end_ms <= start_ms
            or not text
            or not valid_confidence
        ):
            raise SubtitlePersistenceError(f"第 {index} 个平台字幕段无效")
        return start_ms, end_ms, text, confidence

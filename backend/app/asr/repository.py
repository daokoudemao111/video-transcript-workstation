from __future__ import annotations

import json

from sqlalchemy import delete, desc, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.asr.errors import ASRPersistenceError
from app.asr.types import ASRResult
from app.asr.validation import validate_result
from app.db.models import ASRSegment, Transcript, Video


class ASRRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def replace_result(self, video_id: int, result: ASRResult) -> Transcript:
        result = validate_result(result)
        try:
            with self._session_factory.begin() as session:
                if session.get(Video, video_id) is None:
                    raise ASRPersistenceError(f"Video {video_id} was not found")

                session.execute(
                    delete(ASRSegment).where(ASRSegment.video_id == video_id)
                )
                session.add_all(
                    ASRSegment(
                        video_id=video_id,
                        start_ms=segment.start_ms,
                        end_ms=segment.end_ms,
                        text=segment.text,
                        confidence=segment.confidence,
                        model_name=result.model_name,
                    )
                    for segment in result.segments
                )

                transcript = session.scalar(
                    select(Transcript)
                    .where(Transcript.video_id == video_id)
                    .order_by(desc(Transcript.id))
                    .limit(1)
                )
                if transcript is None:
                    transcript = Transcript(video_id=video_id)
                    session.add(transcript)

                transcript.asr_text = result.full_text
                transcript.language = result.language
                transcript.model_info = json.dumps(
                    {
                        "mode": result.mode.value,
                        "model_name": result.model_name,
                        "parameters": dict(result.model_info),
                    },
                    ensure_ascii=True,
                    sort_keys=True,
                )
                session.flush()
                return transcript
        except ASRPersistenceError:
            raise
        except SQLAlchemyError:
            raise ASRPersistenceError("Failed to persist ASR result") from None

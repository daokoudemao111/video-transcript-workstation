from __future__ import annotations

from sqlalchemy import Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.models.common import IntegerPrimaryKey
from app.db.types import ConflictStatus


class SubtitleSource(IntegerPrimaryKey, TimestampMixin, Base):
    __tablename__ = "subtitle_sources"

    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"))
    source_type: Mapped[str] = mapped_column(String(100))
    language: Mapped[str | None] = mapped_column(String(50))
    raw_content: Mapped[str | None] = mapped_column(Text)
    video: Mapped[Video] = relationship(back_populates="subtitle_sources")
    segments: Mapped[list[SubtitleSegment]] = relationship(cascade="all, delete-orphan")


class SubtitleSegment(IntegerPrimaryKey, Base):
    __tablename__ = "subtitle_segments"

    source_id: Mapped[int] = mapped_column(ForeignKey("subtitle_sources.id", ondelete="CASCADE"))
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)


class ASRSegment(IntegerPrimaryKey, TimestampMixin, Base):
    __tablename__ = "asr_segments"

    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"))
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    model_name: Mapped[str | None] = mapped_column(String(255))


class Transcript(IntegerPrimaryKey, TimestampMixin, Base):
    __tablename__ = "transcripts"

    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"))
    asr_text: Mapped[str | None] = mapped_column(Text)
    fused_text: Mapped[str | None] = mapped_column(Text)
    optimized_text: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(50))
    model_info: Mapped[str | None] = mapped_column(Text)
    video: Mapped[Video] = relationship(back_populates="transcripts")
    segments: Mapped[list[TranscriptSegment]] = relationship(cascade="all, delete-orphan")
    conflicts: Mapped[list[TranscriptConflict]] = relationship(cascade="all, delete-orphan")


class TranscriptSegment(IntegerPrimaryKey, Base):
    __tablename__ = "transcript_segments"

    transcript_id: Mapped[int] = mapped_column(ForeignKey("transcripts.id", ondelete="CASCADE"))
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(100))
    confidence: Mapped[float | None] = mapped_column(Float)
    has_conflict: Mapped[bool] = mapped_column(default=False)


class TranscriptConflict(IntegerPrimaryKey, TimestampMixin, Base):
    __tablename__ = "transcript_conflicts"

    transcript_id: Mapped[int] = mapped_column(ForeignKey("transcripts.id", ondelete="CASCADE"))
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    platform_text: Mapped[str | None] = mapped_column(Text)
    asr_text: Mapped[str | None] = mapped_column(Text)
    selected_text: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(String(255))
    status: Mapped[ConflictStatus] = mapped_column(
        Enum(ConflictStatus), default=ConflictStatus.PENDING
    )


from app.db.models.videos import Video

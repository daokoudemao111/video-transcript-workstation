from __future__ import annotations

from sqlalchemy import Enum, Float, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.models.common import IntegerPrimaryKey
from app.db.types import Platform


class Video(IntegerPrimaryKey, TimestampMixin, Base):
    __tablename__ = "videos"
    __table_args__ = (
        UniqueConstraint("platform", "platform_video_id", name="uq_video_platform_id"),
    )

    platform: Mapped[Platform] = mapped_column(Enum(Platform), nullable=False)
    platform_video_id: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str | None] = mapped_column(String(1000))
    author: Mapped[str | None] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    cover_url: Mapped[str | None] = mapped_column(String(2048))
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    tasks: Mapped[list[TranscriptionTask]] = relationship(
        back_populates="video", cascade="all, delete-orphan", passive_deletes=True
    )
    subtitle_sources: Mapped[list[SubtitleSource]] = relationship(
        back_populates="video", cascade="all, delete-orphan", passive_deletes=True
    )
    transcripts: Mapped[list[Transcript]] = relationship(
        back_populates="video", cascade="all, delete-orphan", passive_deletes=True
    )


from app.db.models.tasks import TranscriptionTask
from app.db.models.transcripts import SubtitleSource, Transcript

from __future__ import annotations

from sqlalchemy import Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.models.common import IntegerPrimaryKey
from app.db.types import ArtifactKind, TaskStatus


class TranscriptionTask(IntegerPrimaryKey, TimestampMixin, Base):
    __tablename__ = "transcription_tasks"

    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"))
    status: Mapped[TaskStatus] = mapped_column(Enum(TaskStatus), default=TaskStatus.WAITING)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    current_stage: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(Text)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    pause_requested: Mapped[bool] = mapped_column(default=False)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    video: Mapped[Video] = relationship(back_populates="tasks")
    events: Mapped[list[TaskEvent]] = relationship(cascade="all, delete-orphan")
    artifacts: Mapped[list[Artifact]] = relationship(cascade="all, delete-orphan")


class TaskEvent(IntegerPrimaryKey, TimestampMixin, Base):
    __tablename__ = "task_events"

    task_id: Mapped[int] = mapped_column(
        ForeignKey("transcription_tasks.id", ondelete="CASCADE")
    )
    event_type: Mapped[str] = mapped_column(String(100))
    message: Mapped[str | None] = mapped_column(Text)


class Artifact(IntegerPrimaryKey, TimestampMixin, Base):
    __tablename__ = "artifacts"

    task_id: Mapped[int] = mapped_column(
        ForeignKey("transcription_tasks.id", ondelete="CASCADE")
    )
    kind: Mapped[ArtifactKind] = mapped_column(Enum(ArtifactKind))
    path: Mapped[str] = mapped_column(String(2048))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    checksum: Mapped[str | None] = mapped_column(String(128))
    complete: Mapped[bool] = mapped_column(default=False)


from app.db.models.videos import Video

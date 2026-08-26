from __future__ import annotations

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.db.models.common import IntegerPrimaryKey


class ExportRecord(IntegerPrimaryKey, TimestampMixin, Base):
    __tablename__ = "export_records"

    transcript_id: Mapped[int] = mapped_column(ForeignKey("transcripts.id", ondelete="CASCADE"))
    format: Mapped[str] = mapped_column(String(20))
    path: Mapped[str] = mapped_column(String(2048))

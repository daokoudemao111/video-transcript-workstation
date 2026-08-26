from __future__ import annotations

from sqlalchemy import Enum, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.db.models.common import IntegerPrimaryKey
from app.db.types import EngineKind, EngineMode


class EngineProfile(IntegerPrimaryKey, TimestampMixin, Base):
    __tablename__ = "engine_profiles"

    name: Mapped[str] = mapped_column(String(255), unique=True)
    kind: Mapped[EngineKind] = mapped_column(Enum(EngineKind))
    mode: Mapped[EngineMode] = mapped_column(Enum(EngineMode))
    base_url: Mapped[str | None] = mapped_column(String(2048))
    model_name: Mapped[str] = mapped_column(String(255))
    api_key_ref: Mapped[str | None] = mapped_column(String(500))
    allow_api_fallback: Mapped[bool] = mapped_column(default=False)

from __future__ import annotations

from sqlalchemy import Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.models.common import IntegerPrimaryKey
from app.db.types import Platform


class PlatformAccount(IntegerPrimaryKey, TimestampMixin, Base):
    __tablename__ = "platform_accounts"

    platform: Mapped[Platform] = mapped_column(Enum(Platform), nullable=False)
    session_path: Mapped[str | None] = mapped_column(String(1024))
    session_valid: Mapped[bool] = mapped_column(default=False)
    collections: Mapped[list[Collection]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )


class Collection(IntegerPrimaryKey, TimestampMixin, Base):
    __tablename__ = "collections"
    __table_args__ = (UniqueConstraint("platform", "platform_collection_id"),)

    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("platform_accounts.id", ondelete="CASCADE")
    )
    platform: Mapped[Platform] = mapped_column(Enum(Platform), nullable=False)
    platform_collection_id: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    account: Mapped[PlatformAccount | None] = relationship(back_populates="collections")

"""Перцептивные хеши медиа — для детекции перезаливов/дубликатов."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class MediaHash(Base):
    __tablename__ = "media_hashes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id"), index=True)
    case_id: Mapped[str | None] = mapped_column(ForeignKey("cases.id"), nullable=True, index=True)
    phash: Mapped[str] = mapped_column(String, index=True)
    kind: Mapped[str] = mapped_column(String, default="image")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())

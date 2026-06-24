"""ORM tables for object & face detection evidence.

Additive only — these tables live in their own module and reference the existing
``cases`` table via a string FK so no existing model is touched. They are
registered against the shared :class:`app.database.Base` and created by the
normal metadata bootstrap.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Detection(Base):
    """A single detected object (or face) in a video frame / image."""

    __tablename__ = "detections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str | None] = mapped_column(
        ForeignKey("cases.id"), nullable=True, index=True
    )
    label: Mapped[str] = mapped_column(String, index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    bbox: Mapped[list] = mapped_column(JSON, default=list)  # [x, y, w, h]
    frame: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=func.now(), index=True
    )


class FaceRecord(Base):
    """A detected face with its embedding vector (for similarity search)."""

    __tablename__ = "faces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str | None] = mapped_column(
        ForeignKey("cases.id"), nullable=True, index=True
    )
    embedding: Mapped[list] = mapped_column(JSON, default=list)  # list[float]
    bbox: Mapped[list] = mapped_column(JSON, default=list)  # [x, y, w, h]
    det_score: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=func.now(), index=True
    )

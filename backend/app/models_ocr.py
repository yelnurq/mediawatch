"""Tables for OCR results extracted from video frames / images.

Additive only — stores one row per OCR text region detected in a frame, linked
back to the owning case. Does not alter any existing table.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class OcrResult(Base):
    """A single OCR text region detected in a frame of a case's media."""

    __tablename__ = "ocr_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(
        String, ForeignKey("cases.id"), index=True, nullable=True
    )
    frame: Mapped[str] = mapped_column(String, default="", index=True)
    text: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    bbox: Mapped[dict] = mapped_column(JSON, default=list)  # [x, y, w, h]
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=func.now(), index=True
    )

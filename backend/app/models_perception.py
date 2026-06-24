"""Tables for the perception layer (speech-to-text / ASR).

Additive only — stores the transcript produced by the ASR provider for a video,
including the per-segment timing JSON. Linked to ``videos.id`` via an FK string
reference so this module never alters existing tables.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Transcript(Base):
    """Speech-to-text result for a single video / media file."""

    __tablename__ = "transcripts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    video_id: Mapped[str] = mapped_column(
        String, ForeignKey("videos.id"), index=True, nullable=True
    )
    engine: Mapped[str] = mapped_column(String, default="")
    language: Mapped[str] = mapped_column(String, default="")
    transcript: Mapped[str] = mapped_column(Text, default="")
    segments: Mapped[list] = mapped_column(JSON, default=list)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=func.now(), index=True
    )

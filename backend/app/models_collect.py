"""Tables for the social-media collectors (YouTube / Telegram / Instagram / TikTok).

Additive only — these tables store the raw provider payloads and the normalized
rows produced by the collectors before they are turned into Videos + Cases.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class RawPayload(Base):
    """Verbatim provider response (one row per fetched object)."""

    __tablename__ = "raw_payloads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String, index=True)
    kind: Mapped[str] = mapped_column(String, index=True)  # video/message/post/search
    external_id: Mapped[str] = mapped_column(String, index=True, default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), index=True)


class CollectedVideo(Base):
    """Normalized collected item linked back to its raw payload."""

    __tablename__ = "collected_videos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String, index=True)
    external_id: Mapped[str] = mapped_column(String, index=True)
    account_handle: Mapped[str] = mapped_column(String, default="", index=True)
    caption: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String, default="")
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    transcript: Mapped[str] = mapped_column(Text, default="")
    raw_payload_id: Mapped[int | None] = mapped_column(
        ForeignKey("raw_payloads.id"), nullable=True, index=True
    )
    ingested_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), index=True)

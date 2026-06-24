"""ORM model for persisted entity-enrichment history.

Additive table only — does not touch existing tables. Links to ``entities.id``
via a string FK reference, following the project convention.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class EnrichmentHistory(Base):
    __tablename__ = "enrichment_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id"), index=True)
    kind: Mapped[str] = mapped_column(String, index=True)  # domain/wallet/telegram
    source: Mapped[str] = mapped_column(String, default="")  # which provider/source
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), index=True)

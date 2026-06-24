"""Дополнительные ORM-таблицы для intel-ops (additive).

Только новые таблицы. Существующие модели в app.models не затрагиваются.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class EntityMonitor(Base):
    """Мониторинг сущности: фиксирует базовый уровень (число кейсов и риск)
    в момент постановки на наблюдение, чтобы потом показывать дельту."""

    __tablename__ = "entity_monitors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id"), index=True)
    baseline_cases: Mapped[int] = mapped_column(Integer, default=0)
    baseline_risk: Mapped[float] = mapped_column(Float, default=0.0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    last_checked: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class DiscoveryCandidate(Base):
    """Канал/пользователь/домен, обнаруженный по упоминанию в собранном посте и
    поставленный в очередь на триаж оператора. Жизненный цикл
    pending → accepted/collected → rejected (которого нет ни в одной существующей
    таблице) — это и есть «фронтир открытий»: оператор одобряет сбор, найденные
    объекты снова пополняют очередь (снежный ком)."""

    __tablename__ = "discovery_candidates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_id: Mapped[str | None] = mapped_column(
        ForeignKey("entities.id"), nullable=True, index=True
    )
    entity_type: Mapped[str] = mapped_column(String, index=True)  # telegram_channel/telegram_user/...
    entity_value: Mapped[str] = mapped_column(String, index=True)
    source_channel: Mapped[str] = mapped_column(String, default="")
    source_raw_payload_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String, default="pending", index=True)  # pending/accepted/collected/rejected
    mention_count: Mapped[int] = mapped_column(Integer, default=1)
    collected_by: Mapped[str | None] = mapped_column(String, nullable=True)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())

"""ORM-модель для движка правил оповещений (additive).

Таблица ``alert_rules`` хранит пользовательские правила, которые применяются к
кейсам: при совпадении категории, порога риска и индикатора выполняется
действие (alert / escalate / notify).

Использует SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` как ``app/models.py``.
Только добавление — существующие таблицы не затрагиваются.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AlertRule(Base):
    __tablename__ = "alert_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, index=True)
    category: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    min_risk: Mapped[float] = mapped_column(Float, default=0.0)
    indicator: Mapped[str | None] = mapped_column(String, nullable=True)
    action: Mapped[str] = mapped_column(String, default="alert")  # alert/escalate/notify
    severity: Mapped[str] = mapped_column(String, default="high")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    hits: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), index=True)

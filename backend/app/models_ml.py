"""ORM table(s) for the hybrid ML risk engine.

Additive only — defines its own table importing the shared declarative
``Base``; it never alters the existing tables. Links to ``cases`` via a string
FK ref so import order does not matter.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class RiskScore(Base):
    """A persisted hybrid risk scoring of a case.

    One row per scoring run; the latest row for a ``case_id`` reflects the most
    recent blend of the deterministic rule score and the ML layer.
    """

    __tablename__ = "risk_scores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)

    rule_score: Mapped[float] = mapped_column(Float, default=0.0)
    ml_score: Mapped[float] = mapped_column(Float, default=0.0)
    final_score: Mapped[float] = mapped_column(Float, default=0.0, index=True)

    factors: Mapped[list] = mapped_column(JSON, default=list)
    model_version: Mapped[str] = mapped_column(String, default="")

    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=func.now(), index=True
    )

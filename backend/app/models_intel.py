"""Intelligence-layer tables (additive only).

These models extend the schema with persisted artefacts used by the
similar-cases engine. They import the shared ``Base`` so they register on the
same metadata and are created by the startup ``create_all`` without touching or
altering any existing table.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class CaseEmbedding(Base):
    """Persisted OpenAI embedding vector for a single case "document".

    One row per case (``case_id`` unique). ``vector`` stores the raw float list
    as JSON so the table works on SQLite/Postgres alike without a vector
    extension; cosine similarity is computed in Python.
    """

    __tablename__ = "case_embeddings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(
        ForeignKey("cases.id"), unique=True, index=True
    )
    vector: Mapped[list] = mapped_column(JSON, default=list)
    model: Mapped[str] = mapped_column(String, default="")
    dim: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())

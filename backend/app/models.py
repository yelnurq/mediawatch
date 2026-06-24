"""SQLAlchemy ORM models for the investigation platform."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


# ---------------------------------------------------------------------------
# Accounts (social-media authors)
# ---------------------------------------------------------------------------
class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    username: Mapped[str] = mapped_column(String, index=True)
    display_name: Mapped[str] = mapped_column(String)
    platform: Mapped[str] = mapped_column(String, index=True)
    followers: Mapped[int] = mapped_column(Integer, default=0)
    avg_risk: Mapped[float] = mapped_column(Float, default=0.0)
    verified: Mapped[bool] = mapped_column(default=False)
    # Watchlist / influencer intelligence. Added to existing DBs via an idempotent
    # ALTER (see scripts/seed_influencers.py) since the app does not auto-migrate.
    status: Mapped[str] = mapped_column(String, default="active", index=True)  # active / watchlist / licensed
    account_type: Mapped[str] = mapped_column(String, default="")  # "" / influencer / bookmaker
    notes: Mapped[str] = mapped_column(Text, default="")
    # WS4 — licensed/official advertisers (excluded from violation scoring but kept
    # as graph nodes). Added to existing DBs via idempotent ALTER.
    license_no: Mapped[str] = mapped_column(String, default="")
    license_issuer: Mapped[str] = mapped_column(String, default="")
    license_valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    license_source: Mapped[str] = mapped_column(String, default="")
    country: Mapped[str] = mapped_column(String, default="")
    city: Mapped[str] = mapped_column(String, default="")
    bio: Mapped[str] = mapped_column(Text, default="")
    # §1 — авто-собранный профиль (заполняется коллектором при наличии ключа/куки)
    media_count: Mapped[int] = mapped_column(Integer, default=0)
    external_links: Mapped[list] = mapped_column(JSON, default=list)
    contacts: Mapped[list] = mapped_column(JSON, default=list)
    last_analyzed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())

    videos: Mapped[list["Video"]] = relationship(back_populates="account")


# ---------------------------------------------------------------------------
# Campaigns (coordinated fraud networks)
# ---------------------------------------------------------------------------
class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    category: Mapped[str] = mapped_column(String, index=True)
    risk: Mapped[float] = mapped_column(Float, default=0.0)
    estimated_reach: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String, default="active")
    explanation: Mapped[str] = mapped_column(Text, default="")
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=func.now())

    videos: Mapped[list["Video"]] = relationship(back_populates="campaign")


# ---------------------------------------------------------------------------
# Videos
# ---------------------------------------------------------------------------
class Video(Base):
    __tablename__ = "videos"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(String)
    platform: Mapped[str] = mapped_column(String, index=True)
    url: Mapped[str] = mapped_column(String, default="")
    thumbnail_color: Mapped[str] = mapped_column(String, default="#1f2937")
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    views: Mapped[int] = mapped_column(Integer, default=0)
    likes: Mapped[int] = mapped_column(Integer, default=0)
    shares: Mapped[int] = mapped_column(Integer, default=0)
    publish_date: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    transcript: Mapped[str] = mapped_column(Text, default="")
    language: Mapped[str] = mapped_column(String, default="en")
    analysis_status: Mapped[str] = mapped_column(String, default="analyzed")

    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    campaign_id: Mapped[str | None] = mapped_column(
        ForeignKey("campaigns.id"), nullable=True, index=True
    )
    source_id: Mapped[str | None] = mapped_column(
        ForeignKey("sources.id"), nullable=True, index=True
    )

    account: Mapped["Account"] = relationship(back_populates="videos")
    campaign: Mapped["Campaign | None"] = relationship(back_populates="videos")
    case: Mapped["Case | None"] = relationship(back_populates="video", uselist=False)


# ---------------------------------------------------------------------------
# Cases (investigations)
# ---------------------------------------------------------------------------
class Case(Base):
    __tablename__ = "cases"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id"), index=True)

    risk_score: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    category: Mapped[str] = mapped_column(String, index=True)
    status: Mapped[str] = mapped_column(String, default="open", index=True)
    priority: Mapped[str] = mapped_column(String, default="medium", index=True)
    severity: Mapped[str] = mapped_column(String, default="medium")

    summary: Mapped[str] = mapped_column(Text, default="")
    verdict: Mapped[str] = mapped_column(Text, default="")

    # Risk contribution breakdown (0-100 each)
    risk_speech: Mapped[float] = mapped_column(Float, default=0.0)
    risk_audio: Mapped[float] = mapped_column(Float, default=0.0)
    risk_ocr: Mapped[float] = mapped_column(Float, default=0.0)
    risk_visual: Mapped[float] = mapped_column(Float, default=0.0)
    risk_metadata: Mapped[float] = mapped_column(Float, default=0.0)
    risk_network: Mapped[float] = mapped_column(Float, default=0.0)
    # Контентная оценка (текст/изображение/видео/аудио) до сетевого вклада —
    # фиксируется один раз, чтобы пересчёт сетевого риска был идемпотентным и
    # не затирал оценку OpenAI assess. §11.
    content_risk: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Structured analysis payloads
    timeline: Mapped[list] = mapped_column(JSON, default=list)
    ocr_evidence: Mapped[list] = mapped_column(JSON, default=list)
    detected_objects: Mapped[list] = mapped_column(JSON, default=list)
    risk_factors: Mapped[list] = mapped_column(JSON, default=list)
    recommendations: Mapped[list] = mapped_column(JSON, default=list)
    subtitles: Mapped[list] = mapped_column(JSON, default=list)
    audio_markers: Mapped[list] = mapped_column(JSON, default=list)
    indicators: Mapped[list] = mapped_column(JSON, default=list)

    # Analyst review / triage workflow
    assignee: Mapped[str] = mapped_column(String, default="")
    analyst_verdict: Mapped[str] = mapped_column(String, default="unreviewed", index=True)
    review_notes: Mapped[str] = mapped_column(Text, default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source_id: Mapped[str | None] = mapped_column(ForeignKey("sources.id"), nullable=True)

    city: Mapped[str] = mapped_column(String, default="")
    country: Mapped[str] = mapped_column(String, default="")
    latitude: Mapped[float] = mapped_column(Float, default=0.0)
    longitude: Mapped[float] = mapped_column(Float, default=0.0)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=func.now(), onupdate=func.now()
    )

    video: Mapped["Video"] = relationship(back_populates="case")


# ---------------------------------------------------------------------------
# Entities (telegram / website / wallet / phone / email)
# ---------------------------------------------------------------------------
class Entity(Base):
    __tablename__ = "entities"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    type: Mapped[str] = mapped_column(String, index=True)  # telegram/website/wallet/phone/email
    value: Mapped[str] = mapped_column(String, index=True)
    risk: Mapped[float] = mapped_column(Float, default=0.0)
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    notes: Mapped[str] = mapped_column(Text, default="")


# ---------------------------------------------------------------------------
# Many-to-many style link tables (kept explicit for query flexibility)
# ---------------------------------------------------------------------------
class CaseEntity(Base):
    __tablename__ = "case_entities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id"), index=True)
    timestamp_seconds: Mapped[int] = mapped_column(Integer, default=0)


class CaseRelation(Base):
    """Similarity links between cases (related-cases panel)."""

    __tablename__ = "case_relations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    related_case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    similarity: Mapped[float] = mapped_column(Float, default=0.0)
    reason: Mapped[str] = mapped_column(String, default="")


# ---------------------------------------------------------------------------
# Sources — continuous collection / ingestion connectors
# ---------------------------------------------------------------------------
class Source(Base):
    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    platform: Mapped[str] = mapped_column(String, index=True)
    name: Mapped[str] = mapped_column(String)
    handle: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default="active")  # active/paused
    collected: Mapped[int] = mapped_column(Integer, default=0)
    flagged: Mapped[int] = mapped_column(Integer, default=0)
    last_run: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


# ---------------------------------------------------------------------------
# Activity / audit log — ingestion + analyst actions
# ---------------------------------------------------------------------------
class ActivityEvent(Base):
    __tablename__ = "activity_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String, index=True)  # ingest/review/case/system/alert
    actor: Mapped[str] = mapped_column(String, default="system")
    case_id: Mapped[str | None] = mapped_column(ForeignKey("cases.id"), nullable=True, index=True)
    message: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), index=True)


# ---------------------------------------------------------------------------
# Watchlists, alerts, comments, runtime settings
# ---------------------------------------------------------------------------
class Watchlist(Base):
    __tablename__ = "watchlists"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    term: Mapped[str] = mapped_column(String, index=True)
    type: Mapped[str] = mapped_column(String, default="keyword")  # keyword/wallet/telegram/domain/category
    severity: Mapped[str] = mapped_column(String, default="high")
    note: Mapped[str] = mapped_column(Text, default="")
    hits: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str | None] = mapped_column(ForeignKey("cases.id"), nullable=True, index=True)
    watchlist_id: Mapped[str | None] = mapped_column(ForeignKey("watchlists.id"), nullable=True)
    title: Mapped[str] = mapped_column(String, default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    severity: Mapped[str] = mapped_column(String, default="high", index=True)
    is_read: Mapped[bool] = mapped_column(default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), index=True)


class Comment(Base):
    __tablename__ = "comments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    author: Mapped[str] = mapped_column(String, default="analyst")
    body: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), index=True)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String, default="")


class CitizenRequest(Base):
    """WS-D — anonymized log of public citizen submissions to the Telegram bot.

    Privacy: NEVER stores a plaintext Telegram user_id — only a salted sha256[:16] hash
    (see telegram_bot.hash_user). Doubles as a labelled training dataset for future KZ
    fraud-model fine-tuning (request_type + resulting case_id + citizen feedback).
    """
    __tablename__ = "citizen_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_hash: Mapped[str] = mapped_column(String(16), index=True)
    request_type: Mapped[str] = mapped_column(String(20), default="text")  # url|photo|video|text|command
    case_id: Mapped[str | None] = mapped_column(String(30), nullable=True, index=True)
    risk_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    category: Mapped[str | None] = mapped_column(String, nullable=True)
    feedback: Mapped[str | None] = mapped_column(String(10), nullable=True)  # correct|wrong
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), index=True)


class Company(Base):
    """Local cache of Kazakhstan's legal-entity registry (egov gbd_ul): BIN/БСН → company.

    Populated from data.egov.kz REST (when EGOV_API_KEY is set) or a one-time import of the
    downloaded open dataset (company_registry.import_registry). Makes BIN checks instant,
    free and offline. Created idempotently by Base.metadata.create_all on startup.
    """
    __tablename__ = "companies"

    bin: Mapped[str] = mapped_column(String(12), primary_key=True)
    name: Mapped[str] = mapped_column(Text, default="")
    name_kk: Mapped[str] = mapped_column(Text, default="")
    registration_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    oked_code: Mapped[str] = mapped_column(String(16), default="", index=True)
    oked_name: Mapped[str] = mapped_column(Text, default="")
    legal_address: Mapped[str] = mapped_column(Text, default="")
    head_name: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(64), default="")
    source: Mapped[str] = mapped_column(String(32), default="egov")
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())

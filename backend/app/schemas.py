"""Pydantic response/request schemas."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
class AccountBrief(ORMModel):
    id: str
    username: str
    display_name: str
    platform: str
    followers: int
    avg_risk: float
    verified: bool
    country: str
    city: str


class AccountDetail(AccountBrief):
    bio: str
    created_at: datetime
    video_count: int = 0
    case_count: int = 0
    campaign_count: int = 0
    risk_over_time: list[dict] = []
    activity_timeline: list[dict] = []
    top_categories: list[dict] = []


# ---------------------------------------------------------------------------
class VideoBrief(ORMModel):
    id: str
    title: str
    platform: str
    views: int
    likes: int
    shares: int
    duration_seconds: int
    publish_date: datetime
    thumbnail_color: str
    analysis_status: str


class CaseBrief(ORMModel):
    id: str
    video_id: str
    risk_score: float
    confidence: float
    category: str
    status: str
    priority: str
    severity: str
    created_at: datetime
    # joined fields
    platform: str = ""
    views: int = 0
    title: str = ""
    author: str = ""


class RelatedCase(BaseModel):
    case_id: str
    title: str
    category: str
    risk_score: float
    similarity: float
    reason: str


class EntityBrief(ORMModel):
    id: str
    type: str
    value: str
    risk: float
    first_seen: datetime
    last_seen: datetime


class CaseEntityRef(BaseModel):
    id: str
    type: str
    value: str
    risk: float
    timestamp_seconds: int = 0


class CaseDetail(ORMModel):
    id: str
    video_id: str
    risk_score: float
    confidence: float
    category: str
    status: str
    priority: str
    severity: str
    summary: str
    verdict: str
    risk_speech: float
    risk_ocr: float
    risk_visual: float
    risk_metadata: float
    risk_network: float
    timeline: list
    ocr_evidence: list
    detected_objects: list
    risk_factors: list
    recommendations: list
    city: str
    country: str
    latitude: float
    longitude: float
    created_at: datetime
    updated_at: datetime
    # joined
    video: VideoBrief
    account: AccountBrief | None = None
    entities: list[CaseEntityRef] = []
    related_cases: list[RelatedCase] = []
    transcript: str = ""
    campaign_id: str | None = None
    campaign_name: str | None = None


# ---------------------------------------------------------------------------
class CampaignBrief(ORMModel):
    id: str
    name: str
    category: str
    risk: float
    estimated_reach: int
    status: str
    first_seen: datetime
    last_seen: datetime
    video_count: int = 0
    account_count: int = 0
    entity_count: int = 0


class CampaignDetail(CampaignBrief):
    explanation: str
    videos: list[VideoBrief] = []
    accounts: list[AccountBrief] = []
    entities: list[EntityBrief] = []


class EntityDetail(EntityBrief):
    notes: str
    linked_cases: list[CaseBrief] = []
    linked_accounts: list[AccountBrief] = []
    timeline: list[dict] = []


# ---------------------------------------------------------------------------
class GraphNode(BaseModel):
    id: str
    type: str
    label: str
    risk: float = 0.0
    meta: dict = {}


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    label: str = "linked"


class GraphResponse(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    neo4j_synced: bool = False


# ---------------------------------------------------------------------------
class CopilotRequest(BaseModel):
    message: str
    case_id: str | None = None


class CopilotResponse(BaseModel):
    reply: str
    citations: list[dict] = []
    suggestions: list[str] = []

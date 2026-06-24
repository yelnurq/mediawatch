"""Investigation feed + case detail."""
from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.auth import require_role
from app.models import (
    Account,
    Campaign,
    Case,
    CaseEntity,
    CaseRelation,
    Entity,
    Video,
)

router = APIRouter(tags=["cases"])


def _brief(c: Case, db: Session) -> dict:
    video = db.get(Video, c.video_id)
    account = db.get(Account, video.account_id) if video else None
    return {
        "id": c.id,
        "video_id": c.video_id,
        "risk_score": c.risk_score,
        "confidence": c.confidence,
        "category": c.category,
        "status": c.status,
        "priority": c.priority,
        "severity": c.severity,
        "created_at": c.created_at.isoformat(),
        "platform": video.platform if video else "",
        "views": video.views if video else 0,
        "title": video.title if video else "",
        "author": account.username if account else "",
    }


def _briefs(rows: list[Case], db: Session) -> list[dict]:
    """Bulk-build case briefs in 2 queries (no N+1)."""
    if not rows:
        return []
    vids = {
        v.id: v
        for v in db.query(Video).filter(Video.id.in_([c.video_id for c in rows])).all()
    }
    acc_ids = {v.account_id for v in vids.values()}
    accs = {
        a.id: a for a in db.query(Account).filter(Account.id.in_(acc_ids)).all()
    } if acc_ids else {}
    out = []
    for c in rows:
        v = vids.get(c.video_id)
        a = accs.get(v.account_id) if v else None
        out.append({
            "id": c.id, "video_id": c.video_id, "risk_score": c.risk_score,
            "confidence": c.confidence, "category": c.category, "status": c.status,
            "priority": c.priority, "severity": c.severity,
            "created_at": c.created_at.isoformat(),
            "platform": v.platform if v else "", "views": v.views if v else 0,
            "title": v.title if v else "", "author": a.username if a else "",
        })
    return out


@router.get("/cases")
def list_cases(
    db: Session = Depends(get_db),
    q: str | None = Query(None, description="Search case id / entity / username"),
    category: str | None = None,
    platform: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    min_risk: float = 0,
    max_risk: float = 100,
    sort: str = "risk_score",
    order: str = "desc",
    page: int = 1,
    page_size: int = 25,
):
    query = db.query(Case).join(Video, Video.id == Case.video_id)
    query = query.filter(Case.risk_score >= min_risk, Case.risk_score <= max_risk)
    if category:
        query = query.filter(Case.category == category)
    if status:
        query = query.filter(Case.status == status)
    if priority:
        query = query.filter(Case.priority == priority)
    if platform:
        query = query.filter(Video.platform == platform)

    if q:
        like = f"%{q}%"
        ent_case_ids = (
            db.query(CaseEntity.case_id)
            .join(Entity, Entity.id == CaseEntity.entity_id)
            .filter(Entity.value.ilike(like))
            .subquery()
        )
        acc_video_ids = (
            db.query(Video.id)
            .join(Account, Account.id == Video.account_id)
            .filter(Account.username.ilike(like))
            .subquery()
        )
        query = query.filter(
            or_(
                Case.id.ilike(like),
                Video.title.ilike(like),
                Case.id.in_(db.query(ent_case_ids.c.case_id)),
                Case.video_id.in_(db.query(acc_video_ids.c.id)),
            )
        )

    sort_col = {
        "risk_score": Case.risk_score,
        "created_at": Case.created_at,
        "confidence": Case.confidence,
        "views": Video.views,
    }.get(sort, Case.risk_score)
    sort_col = sort_col.desc() if order == "desc" else sort_col.asc()

    total = query.count()
    rows = query.order_by(sort_col).offset((page - 1) * page_size).limit(page_size).all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": _briefs(rows, db),
    }


@router.get("/cases/facets")
def facets(db: Session = Depends(get_db)):
    cats = [r[0] for r in db.query(Case.category).distinct().all() if r[0]]
    plats = [r[0] for r in db.query(Video.platform).distinct().all() if r[0]]
    statuses = [r[0] for r in db.query(Case.status).distinct().all() if r[0]]
    prios = [r[0] for r in db.query(Case.priority).distinct().all() if r[0]]
    return {
        "categories": sorted(cats),
        "platforms": sorted(plats),
        "statuses": sorted(statuses),
        "priorities": sorted(prios),
    }


@router.get("/cases/export.csv")
def export_cases(db: Session = Depends(get_db)):
    rows = db.query(Case).order_by(Case.risk_score.desc()).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([
        "case_id", "risk_score", "confidence", "category", "severity", "priority",
        "status", "analyst_verdict", "platform", "views", "author", "city", "country",
        "created_at",
    ])
    for c in rows:
        v = db.get(Video, c.video_id)
        acc = db.get(Account, v.account_id) if v else None
        w.writerow([
            c.id, c.risk_score, c.confidence, c.category, c.severity, c.priority,
            c.status, c.analyst_verdict, v.platform if v else "", v.views if v else 0,
            acc.username if acc else "", c.city, c.country, c.created_at.isoformat(),
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="ai-media-watch-cases.csv"'},
    )


@router.get("/cases/{case_id}")
def case_detail(case_id: str, db: Session = Depends(get_db)):
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    video = db.get(Video, case.video_id)
    account = db.get(Account, video.account_id) if video else None
    campaign = db.get(Campaign, video.campaign_id) if video and video.campaign_id else None

    entity_rows = (
        db.query(CaseEntity, Entity)
        .join(Entity, Entity.id == CaseEntity.entity_id)
        .filter(CaseEntity.case_id == case_id)
        .all()
    )
    entities = [
        {
            "id": e.id, "type": e.type, "value": e.value, "risk": e.risk,
            "timestamp_seconds": ce.timestamp_seconds,
        }
        for ce, e in entity_rows
    ]

    rel_rows = (
        db.query(CaseRelation, Case)
        .join(Case, Case.id == CaseRelation.related_case_id)
        .filter(CaseRelation.case_id == case_id)
        .order_by(CaseRelation.similarity.desc())
        .all()
    )
    related = []
    for cr, rc in rel_rows:
        rv = db.get(Video, rc.video_id)
        related.append(
            {
                "case_id": rc.id,
                "title": rv.title if rv else "",
                "category": rc.category,
                "risk_score": rc.risk_score,
                "similarity": cr.similarity,
                "reason": cr.reason,
            }
        )

    return {
        "id": case.id,
        "video_id": case.video_id,
        "risk_score": case.risk_score,
        "confidence": case.confidence,
        "category": case.category,
        "status": case.status,
        "priority": case.priority,
        "severity": case.severity,
        "summary": case.summary,
        "verdict": case.verdict,
        "risk_speech": case.risk_speech,
        "risk_audio": getattr(case, "risk_audio", 0.0) or 0.0,
        "risk_ocr": case.risk_ocr,
        "risk_visual": case.risk_visual,
        "risk_metadata": case.risk_metadata,
        "risk_network": case.risk_network,
        "timeline": case.timeline,
        "ocr_evidence": case.ocr_evidence,
        "detected_objects": case.detected_objects,
        "risk_factors": case.risk_factors,
        "recommendations": case.recommendations,
        "subtitles": case.subtitles,
        "audio_markers": case.audio_markers,
        "indicators": case.indicators,
        "assignee": case.assignee,
        "analyst_verdict": case.analyst_verdict,
        "review_notes": case.review_notes,
        "reviewed_at": case.reviewed_at.isoformat() if case.reviewed_at else None,
        "city": case.city,
        "country": case.country,
        "latitude": case.latitude,
        "longitude": case.longitude,
        "created_at": case.created_at.isoformat(),
        "updated_at": case.updated_at.isoformat(),
        "transcript": video.transcript if video else "",
        "campaign_id": campaign.id if campaign else None,
        "campaign_name": campaign.name if campaign else None,
        "video": {
            "id": video.id, "title": video.title, "platform": video.platform,
            "url": video.url, "source_id": video.source_id,
            "views": video.views, "likes": video.likes, "shares": video.shares,
            "duration_seconds": video.duration_seconds,
            "publish_date": video.publish_date.isoformat(),
            "thumbnail_color": video.thumbnail_color,
            "analysis_status": video.analysis_status,
        } if video else None,
        "account": {
            "id": account.id, "username": account.username,
            "display_name": account.display_name, "platform": account.platform,
            "followers": account.followers, "avg_risk": account.avg_risk,
            "verified": account.verified, "country": account.country, "city": account.city,
        } if account else None,
        "entities": entities,
        "related_cases": related,
    }


@router.patch("/cases/{case_id}/status")
def update_status(
    case_id: str,
    status: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    case.status = status
    db.commit()
    return {"id": case.id, "status": case.status}

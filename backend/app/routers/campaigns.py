"""Fraud Campaign Detection."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, Campaign, Case, CaseEntity, Entity, Video

router = APIRouter(tags=["campaigns"])


def _aggregate(camp: Campaign, db: Session) -> dict:
    videos = db.query(Video).filter(Video.campaign_id == camp.id).all()
    acc_ids = {v.account_id for v in videos}
    case_ids = [c.id for c in db.query(Case).filter(Case.video_id.in_([v.id for v in videos])).all()] if videos else []
    ent_ids = set()
    if case_ids:
        for ce in db.query(CaseEntity).filter(CaseEntity.case_id.in_(case_ids)).all():
            ent_ids.add(ce.entity_id)
    return {
        "id": camp.id, "name": camp.name, "category": camp.category, "risk": camp.risk,
        "estimated_reach": camp.estimated_reach, "status": camp.status,
        "first_seen": camp.first_seen.isoformat(), "last_seen": camp.last_seen.isoformat(),
        "explanation": camp.explanation,
        "video_count": len(videos), "account_count": len(acc_ids), "entity_count": len(ent_ids),
    }


@router.get("/campaigns")
def list_campaigns(db: Session = Depends(get_db)):
    camps = db.query(Campaign).order_by(Campaign.risk.desc()).all()
    return {"items": [_aggregate(c, db) for c in camps]}


@router.get("/campaigns/{campaign_id}")
def campaign_detail(campaign_id: str, db: Session = Depends(get_db)):
    camp = db.get(Campaign, campaign_id)
    if camp is None:
        raise HTTPException(404, "Campaign not found")
    base = _aggregate(camp, db)
    videos = db.query(Video).filter(Video.campaign_id == camp.id).all()
    acc_ids = {v.account_id for v in videos}
    accounts = db.query(Account).filter(Account.id.in_(acc_ids)).all() if acc_ids else []

    case_ids = [c.id for c in db.query(Case).filter(Case.video_id.in_([v.id for v in videos])).all()] if videos else []
    ent_ids = set()
    if case_ids:
        for ce in db.query(CaseEntity).filter(CaseEntity.case_id.in_(case_ids)).all():
            ent_ids.add(ce.entity_id)
    entities = db.query(Entity).filter(Entity.id.in_(ent_ids)).all() if ent_ids else []

    video_to_case = {c.video_id: c.id for c in db.query(Case).filter(Case.video_id.in_([v.id for v in videos])).all()} if videos else {}

    base["videos"] = [
        {
            "id": v.id, "title": v.title, "platform": v.platform, "views": v.views,
            "likes": v.likes, "shares": v.shares, "duration_seconds": v.duration_seconds,
            "publish_date": v.publish_date.isoformat(), "thumbnail_color": v.thumbnail_color,
            "analysis_status": v.analysis_status, "case_id": video_to_case.get(v.id),
        }
        for v in videos
    ]
    base["accounts"] = [
        {
            "id": a.id, "username": a.username, "display_name": a.display_name,
            "platform": a.platform, "followers": a.followers, "avg_risk": a.avg_risk,
            "verified": a.verified, "country": a.country, "city": a.city,
        }
        for a in accounts
    ]
    base["entities"] = [
        {"id": e.id, "type": e.type, "value": e.value, "risk": e.risk,
         "first_seen": e.first_seen.isoformat(), "last_seen": e.last_seen.isoformat()}
        for e in entities
    ]
    return base

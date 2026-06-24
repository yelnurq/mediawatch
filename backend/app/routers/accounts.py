"""Account Intelligence."""
from __future__ import annotations

from collections import Counter

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, Case, CaseEntity, Entity, Video

router = APIRouter(tags=["accounts"])


@router.get("/accounts")
def list_accounts(db: Session = Depends(get_db), q: str | None = None):
    query = db.query(Account)
    if q:
        query = query.filter(Account.username.ilike(f"%{q}%"))
    rows = query.order_by(Account.avg_risk.desc()).all()
    items = []
    for a in rows:
        vc = db.query(Video).filter(Video.account_id == a.id).count()
        items.append(
            {
                "id": a.id, "username": a.username, "display_name": a.display_name,
                "platform": a.platform, "followers": a.followers, "avg_risk": a.avg_risk,
                "verified": a.verified, "country": a.country, "city": a.city,
                "video_count": vc,
            }
        )
    return {"items": items}


@router.get("/accounts/{account_id}")
def account_detail(account_id: str, db: Session = Depends(get_db)):
    acc = db.get(Account, account_id)
    if acc is None:
        raise HTTPException(404, "Account not found")

    videos = db.query(Video).filter(Video.account_id == account_id).order_by(Video.publish_date).all()
    video_ids = [v.id for v in videos]
    cases = db.query(Case).filter(Case.video_id.in_(video_ids)).all() if video_ids else []
    case_by_video = {c.video_id: c for c in cases}

    campaign_ids = {v.campaign_id for v in videos if v.campaign_id}

    risk_over_time = []
    for v in videos:
        c = case_by_video.get(v.id)
        risk_over_time.append(
            {"date": v.publish_date.date().isoformat(), "risk": c.risk_score if c else 0}
        )

    activity_timeline = [
        {
            "date": v.publish_date.isoformat(), "video_id": v.id, "title": v.title,
            "views": v.views, "risk": case_by_video[v.id].risk_score if v.id in case_by_video else 0,
            "case_id": case_by_video[v.id].id if v.id in case_by_video else None,
        }
        for v in sorted(videos, key=lambda x: x.publish_date, reverse=True)
    ]

    cat_counter = Counter(c.category for c in cases if c.category)
    top_categories = [{"category": k, "count": v} for k, v in cat_counter.most_common()]

    # Список постов/кейсов аккаунта (главный контент при входе), по убыванию риска.
    vid_map = {v.id: v for v in videos}
    case_list = []
    for c in cases:
        v = vid_map.get(c.video_id)
        case_list.append({
            "case_id": c.id, "video_id": c.video_id,
            "title": (v.title if v else "") or c.id,
            "category": c.category, "risk_score": c.risk_score, "severity": c.severity,
            "status": c.status, "platform": v.platform if v else acc.platform,
            "views": v.views if v else 0, "url": v.url if v else "",
            "created_at": c.created_at.isoformat(),
        })
    case_list.sort(key=lambda x: x["risk_score"], reverse=True)

    # «Отпечаток» аккаунта: сущности, извлечённые из его кейсов (telegram/кошельки/домены).
    case_ids = [c.id for c in cases]
    ent_ids: set[str] = set()
    if case_ids:
        ent_ids = {
            ce.entity_id
            for ce in db.query(CaseEntity).filter(CaseEntity.case_id.in_(case_ids)).all()
        }
    ent_rows = (
        db.query(Entity).filter(Entity.id.in_(ent_ids)).order_by(Entity.risk.desc()).all()
        if ent_ids
        else []
    )
    linked_entities = [
        {"id": e.id, "type": e.type, "value": e.value, "risk": e.risk} for e in ent_rows[:12]
    ]

    # Сетевые соседи: другие аккаунты, делящие с этим сущности (по числу общих сущностей).
    related_accounts = []
    if ent_ids:
        rows = db.query(CaseEntity).filter(CaseEntity.entity_id.in_(ent_ids)).all()
        other_case_ids = {ce.case_id for ce in rows} - set(case_ids)
        if other_case_ids:
            ocases = db.query(Case).filter(Case.id.in_(other_case_ids)).all()
            ovids = {
                v.id: v
                for v in db.query(Video).filter(Video.id.in_([c.video_id for c in ocases])).all()
            }
            case_to_acc = {}
            for c in ocases:
                v = ovids.get(c.video_id)
                if v and v.account_id and v.account_id != account_id:
                    case_to_acc[c.id] = v.account_id
            acc_ents: dict[str, set] = {}
            for ce in rows:
                aid = case_to_acc.get(ce.case_id)
                if aid:
                    acc_ents.setdefault(aid, set()).add(ce.entity_id)
            amap = {a.id: a for a in db.query(Account).filter(Account.id.in_(list(acc_ents.keys()))).all()}
            for aid, ents in sorted(acc_ents.items(), key=lambda x: len(x[1]), reverse=True)[:8]:
                a = amap.get(aid)
                if a:
                    related_accounts.append(
                        {"id": a.id, "username": a.username, "platform": a.platform,
                         "avg_risk": a.avg_risk, "shared": len(ents)}
                    )

    return {
        "id": acc.id, "username": acc.username, "display_name": acc.display_name,
        "platform": acc.platform, "followers": acc.followers, "avg_risk": acc.avg_risk,
        "verified": acc.verified, "country": acc.country, "city": acc.city, "bio": acc.bio,
        "media_count": getattr(acc, "media_count", 0) or 0,
        "external_links": getattr(acc, "external_links", None) or [],
        "contacts": getattr(acc, "contacts", None) or [],
        "last_analyzed_at": acc.last_analyzed_at.isoformat() if getattr(acc, "last_analyzed_at", None) else None,
        "created_at": acc.created_at.isoformat(),
        "video_count": len(videos),
        "case_count": len(cases),
        "campaign_count": len(campaign_ids),
        "risk_over_time": risk_over_time,
        "activity_timeline": activity_timeline,
        "top_categories": top_categories,
        "cases": case_list,
        "linked_entities": linked_entities,
        "related_accounts": related_accounts,
    }

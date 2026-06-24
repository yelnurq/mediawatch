"""Entity Intelligence."""
from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, Case, CaseEntity, Entity, Video, Watchlist

router = APIRouter(tags=["entities"])


def _h(key: str, mod: int) -> int:
    return int(hashlib.sha256(key.encode()).hexdigest(), 16) % mod


def enrich(entity: Entity) -> dict:
    """Deterministic mock external-intelligence enrichment per entity type."""
    v = entity.value
    if entity.type == "wallet":
        chain = "Bitcoin" if v.startswith(("1", "3", "bc1")) else "Ethereum"
        return {
            "kind": "On-chain analytics",
            "fields": {
                "Chain": chain,
                "Balance": f"{_h(v+'bal', 50000)/100:.2f} {'BTC' if chain=='Bitcoin' else 'ETH'}",
                "Transactions": _h(v + "tx", 9000) + 40,
                "Counterparties": _h(v + "cp", 600) + 12,
                "Illicit exposure": f"{_h(v+'exp', 70)+20}%",
                "Cluster": ["Mixer-adjacent", "Scam cluster #" + str(_h(v+'cl', 90)),
                            "Exchange deposit"][_h(v, 3)],
            },
        }
    if entity.type == "telegram":
        return {
            "kind": "Channel intelligence",
            "fields": {
                "Subscribers": f"{(_h(v+'sub', 480)+8)*1000:,}",
                "Messages / day": _h(v + "msg", 220) + 8,
                "Admins": _h(v + "adm", 6) + 1,
                "Created": f"{2024 + _h(v+'yr', 2)}-{_h(v+'mo',12)+1:02d}",
                "Invite links seen": _h(v + "inv", 30) + 1,
            },
        }
    if entity.type == "website":
        return {
            "kind": "Domain intelligence",
            "fields": {
                "Domain age": f"{_h(v+'age', 700)+10} days",
                "Registrar": ["NameCheap", "PrivacyGuard LLC", "Njalla", "REG.RU"][_h(v, 4)],
                "SSL": ["Let's Encrypt (90d)", "Self-signed", "None"][_h(v+'ssl', 3)],
                "Hosting country": ["NL", "RU", "SC", "PA", "HK"][_h(v+'geo', 5)],
                "Status": ["Live", "Live", "Parked", "Taken down"][_h(v+'st', 4)],
            },
        }
    if entity.type == "phone":
        return {
            "kind": "Telephony intelligence",
            "fields": {
                "Line type": ["VoIP", "Mobile", "Virtual"][_h(v, 3)],
                "Carrier": ["Twilio", "Unknown VoIP", "MTS", "Vodafone"][_h(v+'c', 4)],
                "Spam reports": _h(v + "sp", 400) + 3,
            },
        }
    if entity.type == "email":
        return {
            "kind": "Identity intelligence",
            "fields": {
                "Provider type": "Privacy / disposable" if "proton" in v or "tutanota" in v else "Webmail",
                "Breach appearances": _h(v + "br", 12),
                "Linked aliases": _h(v + "al", 5) + 1,
            },
        }
    return {"kind": "Intelligence", "fields": {}}


@router.get("/entities")
def list_entities(
    db: Session = Depends(get_db),
    type: str | None = None,
    q: str | None = None,
):
    query = db.query(Entity)
    if type:
        query = query.filter(Entity.type == type)
    if q:
        query = query.filter(Entity.value.ilike(f"%{q}%"))
    rows = query.order_by(Entity.risk.desc()).all()
    counts = {}
    for e in db.query(Entity).all():
        counts[e.type] = counts.get(e.type, 0) + 1
    items = []
    for e in rows:
        link_count = db.query(CaseEntity).filter(CaseEntity.entity_id == e.id).count()
        items.append(
            {
                "id": e.id, "type": e.type, "value": e.value, "risk": e.risk,
                "first_seen": e.first_seen.isoformat(), "last_seen": e.last_seen.isoformat(),
                "linked_cases": link_count,
            }
        )
    return {"items": items, "counts": counts}


@router.get("/entities/{entity_id}")
def entity_detail(entity_id: str, db: Session = Depends(get_db)):
    ent = db.get(Entity, entity_id)
    if ent is None:
        raise HTTPException(404, "Entity not found")

    ce_rows = db.query(CaseEntity).filter(CaseEntity.entity_id == entity_id).all()
    case_ids = [ce.case_id for ce in ce_rows]
    cases = db.query(Case).filter(Case.id.in_(case_ids)).all() if case_ids else []

    linked_cases = []
    account_ids = set()
    timeline = []
    for c in cases:
        v = db.get(Video, c.video_id)
        if v:
            account_ids.add(v.account_id)
        linked_cases.append(
            {
                "id": c.id, "video_id": c.video_id, "risk_score": c.risk_score,
                "confidence": c.confidence, "category": c.category, "status": c.status,
                "priority": c.priority, "severity": c.severity,
                "created_at": c.created_at.isoformat(),
                "platform": v.platform if v else "", "views": v.views if v else 0,
                "title": v.title if v else "",
            }
        )
        timeline.append({"date": c.created_at.isoformat(), "case_id": c.id, "risk": c.risk_score})

    accounts = db.query(Account).filter(Account.id.in_(account_ids)).all() if account_ids else []
    timeline.sort(key=lambda x: x["date"])

    # Со-встречаемость: другие сущности, попадающие в те же кейсы (сетевые соседи).
    co_counts: dict[str, int] = {}
    if case_ids:
        for ce in (
            db.query(CaseEntity)
            .filter(CaseEntity.case_id.in_(case_ids), CaseEntity.entity_id != entity_id)
            .all()
        ):
            co_counts[ce.entity_id] = co_counts.get(ce.entity_id, 0) + 1
    co_occurring = []
    if co_counts:
        omap = {e.id: e for e in db.query(Entity).filter(Entity.id.in_(list(co_counts.keys()))).all()}
        for eid, shared in sorted(co_counts.items(), key=lambda x: x[1], reverse=True)[:8]:
            e = omap.get(eid)
            if e:
                co_occurring.append(
                    {"id": e.id, "type": e.type, "value": e.value, "risk": e.risk, "shared_cases": shared}
                )

    # Состояние реагирования (для панели действий в досье).
    monitored = False
    try:
        from app.models_ops import EntityMonitor

        monitored = (
            db.query(EntityMonitor)
            .filter(EntityMonitor.entity_id == entity_id, EntityMonitor.active.is_(True))
            .first()
            is not None
        )
    except Exception:  # noqa: BLE001
        pass
    watchlisted = db.query(Watchlist).filter(Watchlist.term == ent.value).first() is not None

    return {
        "id": ent.id, "type": ent.type, "value": ent.value, "risk": ent.risk,
        "first_seen": ent.first_seen.isoformat(), "last_seen": ent.last_seen.isoformat(),
        "notes": ent.notes,
        "enrichment": enrich(ent),
        "co_occurring": co_occurring,
        "monitored": monitored,
        "watchlisted": watchlisted,
        "linked_cases": sorted(linked_cases, key=lambda x: x["risk_score"], reverse=True),
        "linked_accounts": [
            {
                "id": a.id, "username": a.username, "display_name": a.display_name,
                "platform": a.platform, "followers": a.followers, "avg_risk": a.avg_risk,
                "verified": a.verified, "country": a.country, "city": a.city,
            }
            for a in accounts
        ],
        "timeline": timeline,
    }

"""Watchlists & alerts — analyst-defined terms and the notification centre."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Alert, Watchlist
from app.security.auth import require_role

router = APIRouter(tags=["watchlists"])


class WatchlistBody(BaseModel):
    term: str
    type: str = "keyword"
    severity: str = "high"
    note: str = ""


@router.get("/watchlists")
def list_watchlists(db: Session = Depends(get_db)):
    rows = db.query(Watchlist).order_by(Watchlist.hits.desc()).all()
    return {
        "items": [
            {
                "id": w.id, "term": w.term, "type": w.type, "severity": w.severity,
                "note": w.note, "hits": w.hits, "enabled": w.enabled,
                "created_at": w.created_at.isoformat(),
            }
            for w in rows
        ]
    }


@router.post("/watchlists")
def create_watchlist(body: WatchlistBody, db: Session = Depends(get_db), user: dict = Depends(require_role("analyst"))):
    if not body.term.strip():
        raise HTTPException(400, "term required")
    slug = "wl_" + re.sub(r"[^a-z0-9]+", "_", body.term.lower())[:24]
    base, i = slug, 1
    while db.get(Watchlist, slug):
        slug = f"{base}_{i}"
        i += 1
    wl = Watchlist(id=slug, term=body.term.strip(), type=body.type,
                   severity=body.severity, note=body.note)
    db.add(wl)
    db.commit()
    return {"id": wl.id, "term": wl.term, "type": wl.type, "severity": wl.severity}


@router.post("/watchlists/{wl_id}/toggle")
def toggle_watchlist(wl_id: str, db: Session = Depends(get_db), user: dict = Depends(require_role("analyst"))):
    wl = db.get(Watchlist, wl_id)
    if wl is None:
        raise HTTPException(404, "Watchlist not found")
    wl.enabled = not wl.enabled
    db.commit()
    return {"id": wl.id, "enabled": wl.enabled}


@router.delete("/watchlists/{wl_id}")
def delete_watchlist(wl_id: str, db: Session = Depends(get_db), user: dict = Depends(require_role("analyst"))):
    wl = db.get(Watchlist, wl_id)
    if wl is None:
        raise HTTPException(404, "Watchlist not found")
    db.delete(wl)
    db.commit()
    return {"deleted": wl_id}


@router.get("/alerts")
def list_alerts(db: Session = Depends(get_db), unread_only: bool = False, limit: int = 50):
    q = db.query(Alert)
    if unread_only:
        q = q.filter(Alert.is_read.is_(False))
    rows = q.order_by(Alert.created_at.desc()).limit(limit).all()
    return {
        "items": [
            {
                "id": a.id, "case_id": a.case_id, "watchlist_id": a.watchlist_id,
                "title": a.title, "detail": a.detail, "severity": a.severity,
                "is_read": a.is_read, "created_at": a.created_at.isoformat(),
            }
            for a in rows
        ],
        "unread": db.query(Alert).filter(Alert.is_read.is_(False)).count(),
        "total": db.query(Alert).count(),
    }


@router.post("/alerts/{alert_id}/read")
def mark_read(alert_id: int, db: Session = Depends(get_db), user: dict = Depends(require_role("analyst"))):
    a = db.get(Alert, alert_id)
    if a is None:
        raise HTTPException(404, "Alert not found")
    a.is_read = True
    db.commit()
    return {"id": a.id, "is_read": True}


@router.post("/alerts/read-all")
def mark_all_read(db: Session = Depends(get_db), user: dict = Depends(require_role("analyst"))):
    n = db.query(Alert).filter(Alert.is_read.is_(False)).update({Alert.is_read: True})
    db.commit()
    return {"marked": n}

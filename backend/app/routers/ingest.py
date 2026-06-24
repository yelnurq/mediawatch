"""Collection / ingestion control — sources & manual collection runs."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.ingestion import collect
from app.models import ActivityEvent, Source
from app.security.auth import require_role

router = APIRouter(tags=["ingest"])


@router.get("/sources")
def list_sources(db: Session = Depends(get_db)):
    rows = db.query(Source).order_by(Source.collected.desc()).all()
    return {
        "items": [
            {
                "id": s.id, "platform": s.platform, "name": s.name, "handle": s.handle,
                "status": s.status, "collected": s.collected, "flagged": s.flagged,
                "last_run": s.last_run.isoformat(), "created_at": s.created_at.isoformat(),
            }
            for s in rows
        ],
        "autocollect": {
            "enabled": settings.autocollect_enabled,
            "interval_seconds": settings.autocollect_interval_seconds,
            "video_cap": settings.autocollect_video_cap,
        },
    }


@router.post("/sources/{source_id}/toggle")
def toggle_source(source_id: str, db: Session = Depends(get_db), user: dict = Depends(require_role("analyst"))):
    s = db.get(Source, source_id)
    if s is None:
        raise HTTPException(404, "Source not found")
    s.status = "paused" if s.status == "active" else "active"
    db.commit()
    return {"id": s.id, "status": s.status}


@router.post("/ingest/run")
def run_ingest(count: int = Query(3, ge=1, le=20), source_id: str | None = None, user: dict = Depends(require_role("analyst"))):
    """Trigger an immediate collection run (synchronous, returns new case ids)."""
    return collect(n=count, source_id=source_id, actor="analyst")


@router.get("/activity")
def activity(db: Session = Depends(get_db), kind: str | None = None, limit: int = 40):
    q = db.query(ActivityEvent)
    if kind:
        q = q.filter(ActivityEvent.kind == kind)
    rows = q.order_by(ActivityEvent.created_at.desc()).limit(limit).all()
    return {
        "items": [
            {
                "id": e.id, "kind": e.kind, "actor": e.actor, "case_id": e.case_id,
                "message": e.message, "meta": e.meta, "created_at": e.created_at.isoformat(),
            }
            for e in rows
        ]
    }

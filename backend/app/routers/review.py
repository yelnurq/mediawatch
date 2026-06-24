"""Analyst review / triage workflow — prioritization queue & verdicts."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, ActivityEvent, Case, Video
from app.security.auth import require_role

router = APIRouter(tags=["review"])

VERDICTS = ["unreviewed", "confirmed", "dismissed", "escalated"]
# Verdict → resulting case status
STATUS_FOR = {"confirmed": "open", "dismissed": "closed", "escalated": "escalated"}


class ReviewBody(BaseModel):
    verdict: str
    notes: str | None = None
    assignee: str | None = None


class BulkReviewBody(BaseModel):
    case_ids: list[str]
    verdict: str
    assignee: str | None = "Lead Analyst"


def _queue_card(c: Case, db: Session) -> dict:
    v = db.get(Video, c.video_id)
    acc = db.get(Account, v.account_id) if v else None
    return {
        "id": c.id, "risk_score": c.risk_score, "confidence": c.confidence,
        "category": c.category, "severity": c.severity, "priority": c.priority,
        "status": c.status, "analyst_verdict": c.analyst_verdict, "assignee": c.assignee,
        "title": v.title if v else "", "platform": v.platform if v else "",
        "views": v.views if v else 0, "author": acc.username if acc else "",
        "created_at": c.created_at.isoformat(),
        "indicators": [i.get("name") for i in (c.indicators or [])][:3],
    }


@router.get("/queue")
def queue(db: Session = Depends(get_db), verdict: str = "unreviewed", limit: int = 60):
    q = db.query(Case)
    if verdict != "all":
        q = q.filter(Case.analyst_verdict == verdict)
    rows = q.order_by(Case.risk_score.desc()).limit(limit).all()

    counts = {v: db.query(Case).filter(Case.analyst_verdict == v).count() for v in VERDICTS}
    return {
        "items": [_queue_card(c, db) for c in rows],
        "counts": counts,
        "total": db.query(Case).count(),
    }


@router.post("/cases/{case_id}/review")
def review_case(
    case_id: str,
    body: ReviewBody,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    if body.verdict not in VERDICTS:
        raise HTTPException(400, f"verdict must be one of {VERDICTS}")
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")

    prev = case.analyst_verdict
    case.analyst_verdict = body.verdict
    if body.notes is not None:
        case.review_notes = body.notes
    if body.assignee is not None:
        case.assignee = body.assignee
    if body.verdict != "unreviewed":
        case.reviewed_at = datetime.utcnow()
        case.status = STATUS_FOR.get(body.verdict, case.status)

    db.add(ActivityEvent(
        kind="review", actor=body.assignee or "analyst", case_id=case_id,
        message=f"Вердикт: {prev} → {body.verdict}" + (f": {body.notes}" if body.notes else ""),
        meta={"verdict": body.verdict, "previous": prev},
    ))
    db.commit()
    return {
        "id": case.id, "analyst_verdict": case.analyst_verdict, "status": case.status,
        "assignee": case.assignee, "review_notes": case.review_notes,
        "reviewed_at": case.reviewed_at.isoformat() if case.reviewed_at else None,
    }


@router.post("/cases/bulk-review")
def bulk_review(
    body: BulkReviewBody,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    if body.verdict not in VERDICTS:
        raise HTTPException(400, f"verdict must be one of {VERDICTS}")
    from datetime import datetime as _dt

    updated = 0
    for cid in body.case_ids:
        case = db.get(Case, cid)
        if case is None:
            continue
        prev = case.analyst_verdict
        case.analyst_verdict = body.verdict
        case.assignee = body.assignee or case.assignee
        if body.verdict != "unreviewed":
            case.reviewed_at = _dt.utcnow()
            case.status = STATUS_FOR.get(body.verdict, case.status)
        db.add(ActivityEvent(
            kind="review", actor=body.assignee or "analyst", case_id=cid,
            message=f"Массовый вердикт: {prev} → {body.verdict}",
            meta={"verdict": body.verdict, "bulk": True},
        ))
        updated += 1
    db.commit()
    return {"updated": updated, "verdict": body.verdict}


@router.get("/cases/{case_id}/activity")
def case_activity(case_id: str, db: Session = Depends(get_db)):
    rows = (
        db.query(ActivityEvent)
        .filter(ActivityEvent.case_id == case_id)
        .order_by(ActivityEvent.created_at.desc())
        .all()
    )
    return {
        "items": [
            {"id": e.id, "kind": e.kind, "actor": e.actor, "message": e.message,
             "created_at": e.created_at.isoformat()}
            for e in rows
        ]
    }

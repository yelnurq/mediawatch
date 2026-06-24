"""Case collaboration — analyst comment threads."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ActivityEvent, Case, Comment
from app.security.auth import require_role

router = APIRouter(tags=["comments"])


class CommentBody(BaseModel):
    body: str
    author: str = "Lead Analyst"


@router.get("/cases/{case_id}/comments")
def list_comments(case_id: str, db: Session = Depends(get_db)):
    rows = (
        db.query(Comment).filter(Comment.case_id == case_id)
        .order_by(Comment.created_at.asc()).all()
    )
    return {
        "items": [
            {"id": c.id, "author": c.author, "body": c.body, "created_at": c.created_at.isoformat()}
            for c in rows
        ]
    }


@router.post("/cases/{case_id}/comments")
def add_comment(case_id: str, body: CommentBody, db: Session = Depends(get_db),
                user: dict = Depends(require_role("analyst"))):
    if db.get(Case, case_id) is None:
        raise HTTPException(404, "Case not found")
    if not body.body.strip():
        raise HTTPException(400, "body required")
    c = Comment(case_id=case_id, author=body.author, body=body.body.strip())
    db.add(c)
    db.flush()
    db.add(ActivityEvent(kind="case", actor=body.author, case_id=case_id,
                         message=f"Comment added: {body.body.strip()[:80]}"))
    db.commit()
    return {"id": c.id, "author": c.author, "body": c.body, "created_at": c.created_at.isoformat()}

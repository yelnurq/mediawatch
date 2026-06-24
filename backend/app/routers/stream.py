"""Server-Sent Events stream of live platform activity.

A real-time feed of ingestion / review / alert events. The frontend consumes it
with EventSource; it is also demoable with `curl -N /api/stream`.
"""
from __future__ import annotations

import json
import time

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.database import SessionLocal
from app.models import ActivityEvent

router = APIRouter(tags=["stream"])


def _event_source(max_seconds: int = 300, poll: float = 2.0):
    db = SessionLocal()
    try:
        last = db.query(ActivityEvent.id).order_by(ActivityEvent.id.desc()).first()
        last_id = last[0] if last else 0
        yield f"event: hello\ndata: {json.dumps({'last_id': last_id})}\n\n"
        elapsed = 0.0
        while elapsed < max_seconds:
            time.sleep(poll)
            elapsed += poll
            rows = (
                db.query(ActivityEvent)
                .filter(ActivityEvent.id > last_id)
                .order_by(ActivityEvent.id.asc())
                .all()
            )
            for e in rows:
                last_id = e.id
                payload = {
                    "id": e.id, "kind": e.kind, "actor": e.actor, "case_id": e.case_id,
                    "message": e.message, "created_at": e.created_at.isoformat(),
                }
                yield f"data: {json.dumps(payload)}\n\n"
            if not rows:
                yield ": keep-alive\n\n"
    finally:
        db.close()


@router.get("/stream")
def stream():
    return StreamingResponse(
        _event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

"""Entity enrichment API.

POST /enrichment/{entity_id}/refresh   run real enrichment now, persist result
GET  /enrichment/{entity_id}           return latest + history (cached)

The refresh endpoint dispatches by the entity's stored ``type`` to the
appropriate real provider (domain / wallet / telegram). Results — including
``unavailable`` ones — are written to ``enrichment_history`` so the GET endpoint
can serve cached data without re-hitting the network. Endpoints never return
500; unreachable providers surface as ``{"status": "unavailable", ...}``.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Entity
from app.models_enrich import EnrichmentHistory
from app.security.auth import require_role

logger = logging.getLogger("amw.routers.enrichment")

router = APIRouter(tags=["enrichment"])


def _serialize(row: EnrichmentHistory) -> dict:
    return {
        "id": row.id,
        "entity_id": row.entity_id,
        "kind": row.kind,
        "source": row.source,
        "data": row.data,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.post("/enrichment/{entity_id}/refresh")
def refresh_enrichment(
    entity_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    ent = db.get(Entity, entity_id)
    if ent is None:
        raise HTTPException(404, "Entity not found")

    try:
        from app.enrichment import enrich_entity

        result = enrich_entity(ent.type, ent.value)
    except Exception as exc:  # noqa: BLE001 - never 500
        logger.warning("enrichment refresh failed for %s: %s", entity_id, exc)
        result = {"status": "unavailable", "reason": f"error: {exc}", "kind": ent.type}

    source = result.get("source") or result.get("kind") or ent.type
    row = EnrichmentHistory(
        entity_id=ent.id,
        kind=result.get("kind", ent.type),
        source=str(source),
        data=result,
    )
    try:
        db.add(row)
        db.commit()
        db.refresh(row)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("could not persist enrichment for %s: %s", entity_id, exc)
        return {"entity_id": entity_id, "result": result, "persisted": False}

    return {"entity_id": entity_id, "result": result, "persisted": True, "history_id": row.id}


@router.get("/enrichment/{entity_id}")
def get_enrichment(entity_id: str, db: Session = Depends(get_db), limit: int = 20):
    ent = db.get(Entity, entity_id)
    if ent is None:
        raise HTTPException(404, "Entity not found")

    rows = (
        db.query(EnrichmentHistory)
        .filter(EnrichmentHistory.entity_id == entity_id)
        .order_by(EnrichmentHistory.created_at.desc())
        .limit(max(1, min(limit, 200)))
        .all()
    )

    history = [_serialize(r) for r in rows]
    latest = history[0] if history else None

    return {
        "entity": {"id": ent.id, "type": ent.type, "value": ent.value, "risk": ent.risk},
        "latest": latest,
        "history": history,
        "count": len(history),
    }

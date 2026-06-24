"""HTTP surface for the NER / identifier-extraction provider.

Self-prefixed under ``/ner``; the integrator mounts the router under ``/api``.
Endpoints degrade gracefully and never return HTTP 500 for a missing optional
dependency / model.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.capabilities import env, has_module
from app.database import get_db
from app.providers import ner as ner_provider

logger = logging.getLogger("amw.routers.ner")

router = APIRouter(prefix="/ner", tags=["ner", "entities"])


class ExtractRequest(BaseModel):
    text: str
    case_id: str | None = None
    persist: bool = False


@router.get("/status")
def status() -> dict:
    """Report which extraction layers are active."""
    current = ner_provider.mode()
    return {
        "provider": "ner-spacy",
        "mode": current,
        "layers": {
            "spacy": has_module("spacy"),
            "spacy_model": env("SPACY_MODEL", "en_core_web_sm"),
            "phonenumbers": has_module("phonenumbers"),
            "stdnum": has_module("stdnum"),
            "llm": bool(env("ANTHROPIC_API_KEY")) and has_module("anthropic"),
        },
    }


@router.post("/extract")
def extract(req: ExtractRequest, db: Session = Depends(get_db)):
    """Extract entities from text. Optionally persist + link to a case."""
    if not req.text or not req.text.strip():
        return {"status": "ok", "entities": [], "count": 0, "mode": ner_provider.mode()}

    entities = ner_provider.extract_entities(req.text)
    payload = {
        "status": "ok",
        "mode": ner_provider.mode(),
        "entities": entities,
        "count": len(entities),
    }

    if req.persist and req.case_id:
        rel = ner_provider.create_relationships(db, req.case_id, entities)
        payload["persistence"] = rel

    return payload

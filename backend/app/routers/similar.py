"""Similar-cases router — embeddings-backed "more like this" investigation aid.

Self-prefixed paths; the integrator mounts the router under ``/api``.

Endpoints:
    GET  /cases/{id}/similar  -> {items:[{case_id,title,category,risk_score,
                                          similarity,reason}], engine}
    POST /similar/rebuild     -> (re)build OpenAI embeddings for every case

Both endpoints are wrapped so they always return HTTP 200 with graceful JSON;
without an OpenAI key the engine degrades to a deterministic heuristic. All
user-facing text is Russian.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import intel_embeddings as E
from app.database import get_db
from app.models import Case
from app.security.auth import require_role

logger = logging.getLogger("amw.similar")

router = APIRouter(tags=["similar"])


@router.get("/cases/{case_id}/similar")
def get_similar(case_id: str, db: Session = Depends(get_db)) -> dict:
    """Top-6 cases most similar to the given case."""
    try:
        case = db.get(Case, case_id)
        if not case:
            return {
                "items": [],
                "engine": "heuristic",
                "error": "Дело не найдено.",
            }
        return E.similar_cases(db, case)
    except Exception as exc:  # noqa: BLE001
        logger.warning("get_similar failed for %s: %s", case_id, exc)
        return {"items": [], "engine": "heuristic", "error": "Внутренняя ошибка."}


@router.post("/similar/rebuild")
def rebuild(
    force: bool = Query(False, description="Пересчитать все эмбеддинги заново"),
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
) -> dict:
    """(Re)build and persist OpenAI embeddings for all cases lacking one.

    Returns a status dict. When OpenAI is unavailable this is a no-op and the
    similarity engine continues to work via the deterministic heuristic.
    """
    try:
        status = E.build_embeddings(db, force=force)
        if status.get("engine") == "heuristic":
            status["message"] = (
                "Ключ OpenAI не задан — эмбеддинги не строятся. "
                "Поиск похожих дел работает по детерминированной эвристике "
                "(общие сущности, категория, близость риска)."
            )
        else:
            status["message"] = (
                f"Эмбеддинги обновлены: построено {status.get('built', 0)}, "
                f"пропущено {status.get('skipped', 0)}."
            )
        return status
    except Exception as exc:  # noqa: BLE001
        logger.warning("rebuild failed: %s", exc)
        return {
            "engine": "heuristic",
            "built": 0,
            "skipped": 0,
            "mode": "fallback",
            "message": "Не удалось построить эмбеддинги; используется эвристика.",
        }

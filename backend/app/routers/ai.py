"""AI Investigator router — grounded financial-crime assistant, executive
summaries and reach forecasting.

All endpoints are robust: any internal failure degrades to a graceful Russian
JSON body with HTTP 200 and a ``mode`` field (``real`` when the OpenAI key is
configured, ``fallback`` otherwise). Everything user-facing is in RUSSIAN.

Endpoints (mounted under ``/api`` by the integrator):
  * ``POST /ai/investigator``           {case_id, message} -> {reply, citations, mode}
  * ``GET  /ai/executive-summary/{id}``                    -> {summary, mode}
  * ``GET  /ai/forecast/{id}``                             -> {current_views, reach_7d,
                                                              reach_30d, narrative, mode}
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import ai_intel
from app.database import get_db
from app.providers import openai_llm
from app.security.auth import require_role

logger = logging.getLogger("amw.ai_intel")

router = APIRouter(tags=["ai-intel"])


# ---------------------------------------------------------------------------
# Request schema (local — we must not edit shared app/schemas.py).
# ---------------------------------------------------------------------------
class InvestigatorRequest(BaseModel):
    case_id: str | None = None
    message: str = ""


def _no_case_reply() -> dict:
    return {
        "reply": (
            "Дело не найдено или не указано. Откройте конкретное дело и задайте "
            "вопрос: я объясню оценку риска, перечислю связанные сущности, опишу "
            "кампанию или предложу дальнейшие действия — всё строго на основании "
            "материалов дела."
        ),
        "citations": [],
        "mode": "fallback",
    }


# ---------------------------------------------------------------------------
# POST /ai/investigator
# ---------------------------------------------------------------------------
@router.post("/ai/investigator")
def investigator(
    req: InvestigatorRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    try:
        ev = ai_intel.gather_evidence(db, req.case_id or "")
        if ev is None:
            return _no_case_reply()

        citations = ai_intel.build_citations(ev)
        context = ai_intel.evidence_to_ru_context(ev)
        user_ru = (
            f"Вопрос аналитика: {req.message.strip() or 'Дайте оценку этому делу.'}\n\n"
            f"ДОКАЗАТЕЛЬСТВА ПО ДЕЛУ:\n{context}"
        )

        res = openai_llm.chat(ai_intel.INVESTIGATOR_SYSTEM_RU, user_ru)
        text = (res.get("text") or "").strip()
        if res.get("mode") == "real" and text:
            return {"reply": text, "citations": citations, "mode": "real"}

        # Deterministic grounded Russian fallback.
        reply = ai_intel.investigator_fallback(ev, req.message)
        return {"reply": reply, "citations": citations, "mode": "fallback"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("investigator failed: %s", exc)
        return {
            "reply": (
                "Произошла внутренняя ошибка при формировании ответа. "
                "Повторите запрос позже."
            ),
            "citations": [],
            "mode": "fallback",
        }


# ---------------------------------------------------------------------------
# GET /ai/executive-summary/{case_id}
# ---------------------------------------------------------------------------
@router.get("/ai/executive-summary/{case_id}")
def executive_summary(case_id: str, db: Session = Depends(get_db)):
    try:
        ev = ai_intel.gather_evidence(db, case_id)
        if ev is None:
            return {
                "summary": f"Дело {case_id} не найдено.",
                "mode": "fallback",
            }

        res = openai_llm.chat(
            ai_intel.EXEC_SUMMARY_SYSTEM_RU,
            ai_intel.exec_summary_user_ru(ev),
        )
        text = (res.get("text") or "").strip()
        if res.get("mode") == "real" and text:
            return {"summary": text, "mode": "real"}

        return {"summary": ai_intel.exec_summary_fallback(ev), "mode": "fallback"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("executive_summary failed: %s", exc)
        return {
            "summary": (
                f"Не удалось сформировать резюме по делу {case_id} из-за внутренней ошибки."
            ),
            "mode": "fallback",
        }


# ---------------------------------------------------------------------------
# GET /ai/forecast/{case_id}
# ---------------------------------------------------------------------------
@router.get("/ai/forecast/{case_id}")
def forecast(case_id: str, db: Session = Depends(get_db)):
    try:
        ev = ai_intel.gather_evidence(db, case_id)
        if ev is None:
            return {
                "current_views": 0,
                "reach_7d": 0,
                "reach_30d": 0,
                "narrative": f"Дело {case_id} не найдено.",
                "mode": "fallback",
            }

        model = ai_intel.forecast_model(ev)

        res = openai_llm.chat(
            ai_intel.FORECAST_SYSTEM_RU,
            ai_intel.forecast_user_ru(ev, model),
        )
        text = (res.get("text") or "").strip()
        if res.get("mode") == "real" and text:
            narrative, mode = text, "real"
        else:
            narrative, mode = ai_intel.forecast_fallback_narrative(ev, model), "fallback"

        return {
            "current_views": model["current_views"],
            "reach_7d": model["reach_7d"],
            "reach_30d": model["reach_30d"],
            "narrative": narrative,
            "mode": mode,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("forecast failed: %s", exc)
        return {
            "current_views": 0,
            "reach_7d": 0,
            "reach_30d": 0,
            "narrative": (
                f"Не удалось построить прогноз по делу {case_id} из-за внутренней ошибки."
            ),
            "mode": "fallback",
        }

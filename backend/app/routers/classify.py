"""LLM-классификация и перевод — поверх провайдера OpenAI с graceful fallback.

POST /ai/classify   — определить тип мошеннической схемы по тексту.
POST /cases/{id}/translate — перевести транскрипт видео кейса на русский.

Провайдер openai_llm сам gated на наличие ключа: при mode!=real здесь
включается детерминированный fallback (лексический детектор / исходный текст),
а ответ всегда отдаётся HTTP 200 с понятным русским содержимым.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Case
from app.providers import openai_llm
from app.security.auth import require_role

logger = logging.getLogger("amw.classify")
router = APIRouter(tags=["classify"])


class ClassifyBody(BaseModel):
    text: str


@router.post("/ai/classify")
def classify_text(body: ClassifyBody, user: dict = Depends(require_role("analyst"))):
    """Классифицировать текст. При недоступности LLM — лексический детектор."""
    text = (body.text or "").strip()
    if not text:
        return {"category": "Investment Fraud", "mode": "fallback",
                "scheme": "Пустой текст — категория по умолчанию.", "indicators": []}
    try:
        if openai_llm.available():
            res = openai_llm.classify(text)
            if res.get("mode") == "real":
                return res
    except Exception as exc:  # noqa: BLE001
        logger.warning("classify LLM failed: %s", exc)

    # Fallback — лексический детектор категории.
    try:
        from app.risk_engine import detect_category

        category, _hits = detect_category(text)
    except Exception as exc:  # noqa: BLE001
        logger.warning("classify fallback failed: %s", exc)
        category = "Investment Fraud"
    return {"category": category, "mode": "fallback"}


@router.post("/cases/{case_id}/translate")
def translate_case(case_id: str, db: Session = Depends(get_db), user: dict = Depends(require_role("analyst"))):
    """Перевести транскрипт видео кейса на русский. Fallback — исходный текст."""
    case = db.get(Case, case_id)
    if case is None:
        return {"text": "", "mode": "fallback", "error": "Кейс не найден"}

    source_text = ""
    try:
        if case.video is not None:
            source_text = (case.video.transcript or "").strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("translate: video load failed: %s", exc)

    if not source_text:
        return {"text": "", "mode": "fallback"}

    try:
        if openai_llm.available():
            res = openai_llm.translate_ru(source_text)
            if res.get("mode") == "real" and res.get("text"):
                return {"text": res["text"], "mode": "real"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("translate LLM failed: %s", exc)

    return {"text": source_text, "mode": "fallback", "source_lang": "unknown"}

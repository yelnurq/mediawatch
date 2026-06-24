"""Case-level fraud intelligence endpoints.

Manipulation Index, synthetic comment analysis, potential-damage assessment and
a scheme chronology — all computed from real case data with deterministic
Russian fallbacks. The OpenAI provider is used only to *refine* output when a
real key is present; absence of a key never degrades correctness or fails a
request. Every endpoint is wrapped so it returns HTTP 200 with graceful JSON.
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import intel_metrics as M
from app.database import get_db
from app.models import Account, Campaign, Case, CaseEntity, Entity, Video
from app.providers import openai_llm

logger = logging.getLogger("amw.case_intel")

router = APIRouter(tags=["case-intel"])


# ---------------------------------------------------------------------------
# Shared loaders
# ---------------------------------------------------------------------------
def _load_case(db: Session, case_id: str) -> tuple[Case | None, Video | None, Account | None]:
    case = db.get(Case, case_id)
    if not case:
        return None, None, None
    video = db.get(Video, case.video_id) if case.video_id else None
    account = db.get(Account, video.account_id) if video and video.account_id else None
    return case, video, account


def _linked_entities(db: Session, case_id: str) -> list[dict]:
    rows = (
        db.query(Entity)
        .join(CaseEntity, CaseEntity.entity_id == Entity.id)
        .filter(CaseEntity.case_id == case_id)
        .all()
    )
    out: list[dict] = []
    for e in rows:
        out.append({
            "id": e.id,
            "type": e.type,
            "value": e.value,
            "risk": e.risk,
            "first_seen": e.first_seen,
        })
    return out


def _linked_account_count(db: Session, case: Case, video: Video | None) -> int:
    """Accounts implicated through the case's campaign (coordination footprint)."""
    if not video or not video.campaign_id:
        return 1 if video else 0
    try:
        account_ids = (
            db.query(Video.account_id)
            .filter(Video.campaign_id == video.campaign_id)
            .distinct()
            .count()
        )
        return max(int(account_ids), 1)
    except Exception:  # noqa: BLE001
        return 1


# ---------------------------------------------------------------------------
# 1) Manipulation Index
# ---------------------------------------------------------------------------
@router.get("/cases/{case_id}/manipulation")
def manipulation(case_id: str, db: Session = Depends(get_db)):
    try:
        case, video, _ = _load_case(db, case_id)
        if not case:
            return {"index": 0, "breakdown": [], "mode": "fallback",
                    "error": "Дело не найдено"}

        transcript = (video.transcript if video else "") or ""
        title = (video.title if video else "") or ""
        result = M.manipulation_index(
            transcript=transcript,
            title=title,
            summary=case.summary or "",
            indicators=case.indicators,
            base_risk=case.risk_score or 0.0,
        )
        mode = "fallback"

        # Optional LLM refinement — only when a real key is configured.
        if openai_llm.available():
            try:
                system = (
                    "Ты эксперт по выявлению манипулятивных приёмов в мошеннической "
                    "видео-рекламе. Оцени пять факторов манипуляции по шкале 0-100 и "
                    "верни СТРОГО JSON вида "
                    '{"urgency":N,"pressure":N,"income":N,"fomo":N,"emotion":N}. '
                    "Только JSON, без пояснений."
                )
                user = (
                    f"Заголовок: {title}\n"
                    f"Категория: {case.category}\n"
                    f"Транскрипт: {transcript[:2500]}\n"
                    f"Индикаторы: {json.dumps(case.indicators or [], ensure_ascii=False)[:600]}"
                )
                resp = openai_llm.chat(system, user, temperature=0.0, max_tokens=200)
                if resp.get("mode") == "real" and resp.get("text"):
                    parsed = _parse_factor_json(resp["text"])
                    if parsed:
                        result = _blend_factors(result, parsed)
                        mode = "real"
            except Exception as exc:  # noqa: BLE001
                logger.warning("manipulation LLM refine failed: %s", exc)

        return {"index": result["index"], "breakdown": result["breakdown"], "mode": mode}
    except Exception as exc:  # noqa: BLE001
        logger.exception("manipulation failed: %s", exc)
        return {"index": 0, "breakdown": [], "mode": "fallback", "error": str(exc)[:160]}


_FACTOR_KEY_TO_LABEL = {
    "urgency": "Срочность",
    "pressure": "Давление / эксклюзивность",
    "income": "Обещания дохода",
    "fomo": "FOMO (страх упустить)",
    "emotion": "Эмоциональные триггеры",
}
_LABEL_TO_KEY = {v: k for k, v in _FACTOR_KEY_TO_LABEL.items()}


def _parse_factor_json(text: str) -> dict | None:
    try:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end < 0:
            return None
        data = json.loads(text[start:end + 1])
        out: dict[str, float] = {}
        for k in _FACTOR_KEY_TO_LABEL:
            if k in data:
                out[k] = max(0.0, min(100.0, float(data[k])))
        return out or None
    except Exception:  # noqa: BLE001
        return None


def _blend_factors(deterministic: dict, llm_scores: dict) -> dict:
    breakdown = []
    weights = {"urgency": 1.15, "pressure": 1.0, "income": 1.35, "fomo": 1.1, "emotion": 1.0}
    ws = 0.0
    wt = 0.0
    for item in deterministic["breakdown"]:
        key = _LABEL_TO_KEY.get(item["factor"])
        score = item["score"]
        if key and key in llm_scores:
            score = round(score * 0.5 + llm_scores[key] * 0.5, 1)
        breakdown.append({"factor": item["factor"], "score": score})
        w = weights.get(key, 1.0)
        ws += score * w
        wt += w
    index = round(ws / wt, 1) if wt else deterministic["index"]
    return {"index": max(0.0, min(100.0, index)), "breakdown": breakdown}


# ---------------------------------------------------------------------------
# 2) Comments analysis
# ---------------------------------------------------------------------------
@router.get("/cases/{case_id}/comments-analysis")
def comments_analysis(case_id: str, db: Session = Depends(get_db)):
    try:
        case, video, _ = _load_case(db, case_id)
        if not case:
            return {
                "engagement": "low", "probability": 0,
                "signals": {"intent_to_pay": 0, "trust": 0, "deception": 0, "engagement": 0},
                "sample_comments": [], "mode": "fallback", "error": "Дело не найдено",
            }

        # Для добавленных вручную / загруженных файлом кейсов комментарии не
        # собирались — не выдумываем их.
        if (case.source_id or "") in ("src_upload", "src_manual"):
            return {
                "engagement": "unknown", "probability": 0,
                "signals": {"intent_to_pay": 0, "trust": 0, "deception": 0, "engagement": 0},
                "sample_comments": [], "mode": "none",
                "note": "Комментарии не собирались: контент добавлен вручную или загружен файлом.",
            }

        comments = M.synth_comments(case_id, category=case.category or "")
        analysis = M.analyze_comments(comments, base_risk=case.risk_score or 0.0)
        mode = "fallback"

        if openai_llm.available():
            try:
                system = (
                    "Ты аналитик мошеннических схем. По набору комментариев оцени "
                    "четыре сигнала 0-100 и верни СТРОГО JSON "
                    '{"intent_to_pay":N,"trust":N,"deception":N,"engagement":N}.'
                )
                user = "Комментарии:\n" + "\n".join(
                    f"- {c['text']} ({c['label']})" for c in comments
                )
                resp = openai_llm.chat(system, user, temperature=0.0, max_tokens=160)
                if resp.get("mode") == "real" and resp.get("text"):
                    parsed = _parse_signal_json(resp["text"])
                    if parsed:
                        analysis = _reblend_signals(analysis, parsed)
                        mode = "real"
            except Exception as exc:  # noqa: BLE001
                logger.warning("comments LLM refine failed: %s", exc)

        return {
            "engagement": analysis["engagement"],
            "probability": analysis["probability"],
            "signals": analysis["signals"],
            "sample_comments": comments,
            "mode": mode,
        }
    except Exception as exc:  # noqa: BLE001
        logger.exception("comments-analysis failed: %s", exc)
        return {
            "engagement": "low", "probability": 0,
            "signals": {"intent_to_pay": 0, "trust": 0, "deception": 0, "engagement": 0},
            "sample_comments": [], "mode": "fallback", "error": str(exc)[:160],
        }


def _parse_signal_json(text: str) -> dict | None:
    try:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end < 0:
            return None
        data = json.loads(text[start:end + 1])
        out: dict[str, float] = {}
        for k in ("intent_to_pay", "trust", "deception", "engagement"):
            if k in data:
                out[k] = max(0.0, min(100.0, float(data[k])))
        return out or None
    except Exception:  # noqa: BLE001
        return None


def _reblend_signals(analysis: dict, llm: dict) -> dict:
    sig = dict(analysis["signals"])
    for k, v in llm.items():
        sig[k] = round(sig.get(k, 0.0) * 0.5 + v * 0.5, 1)
    probability = round(
        min(100.0, sig["intent_to_pay"] * 0.45 + sig["trust"] * 0.25 + sig["deception"] * 0.30), 1
    )
    eng = sig["engagement"]
    level = "high" if eng >= 70 else ("medium" if eng >= 40 else "low")
    return {"signals": sig, "probability": probability, "engagement": level}


# ---------------------------------------------------------------------------
# 3) Potential damage
# ---------------------------------------------------------------------------
@router.get("/cases/{case_id}/damage")
def damage(case_id: str, db: Session = Depends(get_db)):
    try:
        case, video, _ = _load_case(db, case_id)
        if not case:
            return {"level": "low", "score": 0, "factors": [], "error": "Дело не найдено"}

        entities = _linked_entities(db, case_id)
        contact_count = len(entities)
        account_count = _linked_account_count(db, case, video)

        result = M.damage_assessment(
            views=video.views if video else 0,
            likes=video.likes if video else 0,
            shares=video.shares if video else 0,
            account_count=account_count,
            contact_count=contact_count,
            base_risk=case.risk_score or 0.0,
        )
        return result
    except Exception as exc:  # noqa: BLE001
        logger.exception("damage failed: %s", exc)
        return {"level": "low", "score": 0, "factors": [], "error": str(exc)[:160]}


# ---------------------------------------------------------------------------
# 4) Scheme timeline
# ---------------------------------------------------------------------------
@router.get("/cases/{case_id}/scheme-timeline")
def scheme_timeline(case_id: str, db: Session = Depends(get_db)):
    try:
        case, video, _ = _load_case(db, case_id)
        if not case:
            return {"events": [], "error": "Дело не найдено"}

        entities = _linked_entities(db, case_id)

        # Ручной ввод / загрузка: показываем только реальные события, без синтетики.
        if (case.source_id or "") in ("src_upload", "src_manual"):
            events = []
            when = (video.publish_date if video else case.created_at)
            events.append({
                "date": when.isoformat() if when else "",
                "title": "Контент добавлен в систему",
                "detail": "Источник: ручной ввод / загрузка файла.",
            })
            if entities:
                events.append({
                    "date": (case.created_at.isoformat() if case.created_at else ""),
                    "title": "Извлечены контактные сущности",
                    "detail": f"Обнаружено сущностей: {len(entities)}.",
                })
            return {"events": events}

        campaign = None
        if video and video.campaign_id:
            campaign = db.get(Campaign, video.campaign_id)

        return M.scheme_timeline(
            publish_date=video.publish_date if video else None,
            entities=entities,
            campaign_first_seen=campaign.first_seen if campaign else None,
            campaign_name=campaign.name if campaign else "",
            views=video.views if video else 0,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("scheme-timeline failed: %s", exc)
        return {"events": [], "error": str(exc)[:160]}

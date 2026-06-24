"""Применение результата видео-конвейера (providers.video.analyze_video) к уже
существующему кейсу собранного видео: реальные сцены/аудио/объекты, честная
переоценка риска через OpenAI assess и §6-fusion. Используется при скачивании
медиа собранного ролика (тот же путь, что и для загруженных файлов в media.py).
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.models import Account, ActivityEvent, Case, Video
from app.pipeline import analyze

logger = logging.getLogger("amw.video_apply")


def apply_video_analysis(db: Session, video: Video, case: Case, vres: dict) -> dict:
    """Обновляет video+case реальными результатами покадрового анализа. Возвращает сводку."""
    transcript = (vres.get("transcript") or "").strip()
    ocr_text = (vres.get("ocr_text") or "").strip()
    objects = list(vres.get("objects") or [])
    brands = list(vres.get("brands") or [])
    is_fake_payout = bool(vres.get("is_fake_payout"))
    combined = "\n".join(p for p in (transcript, ocr_text) if p).strip()

    if not combined and not objects:
        return {"status": "empty", "reason": "конвейер не извлёк ни речи, ни текста/объектов кадров"}

    account = db.get(Account, video.account_id)
    video.transcript = combined or video.transcript
    if vres.get("duration"):
        video.duration_seconds = int(vres["duration"]) or video.duration_seconds

    # Базовый прогон — для сущностей и поканального breakdown.
    result = analyze({
        "id": video.id, "title": video.title, "transcript": combined or video.title,
        "duration_seconds": video.duration_seconds, "views": video.views,
        "author": account.username if account else "",
    })

    # Честная переоценка по реально распознанному контенту (Vision/OCR/ASR).
    analysis_mode = "fallback"
    try:
        from app.providers import openai_llm

        if openai_llm.available() and (combined or objects):
            a = openai_llm.assess(combined or video.title, objects)
            if a.get("mode") == "real":
                analysis_mode = "real"
                result.category = a["category"]
                result.risk_score = a["risk"]
                result.severity = a["severity"]
                result.summary = a.get("summary") or result.summary
                result.indicators = [
                    {"name": i, "category": a["category"], "channel": "visual",
                     "severity": a["severity"], "matched_phrases": []}
                    for i in (a.get("indicators") or [])
                ]
                if not a.get("is_fraud"):
                    result.risk_score = min(result.risk_score, 20.0)
                    result.severity = "low"
                    result.priority = "P4"
                    result.breakdown = {k: result.risk_score for k in result.breakdown}
                    result.risk_factors = []
                    result.recommendations = ["Признаков финансового мошенничества не обнаружено."]
                    result.verdict = ("ВЕРДИКТ: НИЗКИЙ РИСК — признаки финансового мошенничества "
                                      "не обнаружены. " + (a.get("summary") or ""))
                else:
                    result.verdict = (f"ВЕРДИКТ: {result.severity.upper()} РИСК — "
                                      f"«{result.category}». " + (a.get("summary") or ""))
    except Exception as exc:  # noqa: BLE001
        logger.warning("video_apply assess failed: %s", exc)

    # Обнаруженные объекты = Vision-объекты + бренды казино/букмекеров/платёжек.
    detected_objects = [{"label": str(o), "confidence": 0.9, "source": "vision"} for o in objects]
    for br in brands:
        detected_objects.append({"label": f"Бренд: {br}", "confidence": 0.92, "source": "vision-brand"})

    if is_fake_payout:
        result.indicators = list(result.indicators or []) + [{
            "name": "Поддельный скриншот выплаты/баланса", "category": result.category,
            "channel": "visual", "severity": "high", "matched_phrases": [],
        }]
        if result.risk_score < 60:
            result.risk_score = 60.0
            result.severity = "high"

    # §6 Комбинированный анализ: визуал + речь повышают вероятность.
    if vres.get("visual_fraud") and transcript and result.risk_score >= 40:
        result.risk_score = min(100.0, round(result.risk_score + 12.0, 1))
        if result.risk_score >= 75:
            result.severity = "critical"
        elif result.risk_score >= 60:
            result.severity = "high"
        result.indicators = list(result.indicators or []) + [{
            "name": "Совпадение визуальных и аудио-признаков (видео + речь)",
            "category": result.category, "channel": "fusion", "severity": "high",
            "matched_phrases": [],
        }]

    # Сцены / аудио-сегменты / OCR кадров.
    # Сцены уже содержат timestamp/label/text/ocr/objects/image(миниатюра)/flagged.
    timeline = list(vres.get("scene_timeline") or [])
    audio_markers = [
        {"timestamp_seconds": m.get("timestamp_seconds", 0), "text": m.get("text", "")}
        for m in (vres.get("audio_markers") or [])
    ]
    ocr_evidence = [
        {"text": ln.strip(), "confidence": 0.9, "frame": i}
        for i, ln in enumerate(ocr_text.splitlines()) if ln.strip()
    ][:20]

    # Запись в кейс.
    case.category = result.category
    case.risk_score = result.risk_score
    case.severity = result.severity
    case.confidence = result.confidence
    case.priority = result.priority
    case.summary = result.summary
    case.verdict = result.verdict
    case.indicators = result.indicators
    case.risk_factors = result.risk_factors
    case.recommendations = result.recommendations
    case.risk_speech = result.breakdown.get("speech", 0.0)
    case.risk_audio = result.breakdown.get("audio", 0.0)
    case.risk_ocr = result.breakdown.get("ocr", 0.0)
    case.risk_visual = result.breakdown.get("visual", 0.0)
    case.risk_metadata = result.breakdown.get("metadata", 0.0)
    case.risk_network = result.breakdown.get("network", 0.0)
    case.timeline = timeline
    case.audio_markers = audio_markers
    case.subtitles = []
    case.ocr_evidence = ocr_evidence
    case.detected_objects = detected_objects
    db.flush()

    # Сущности из распознанного контента + оповещения.
    entity_values: list[str] = []
    try:
        from app.providers import ner

        ner.create_relationships(db, case.id, result.entities)
        entity_values = [e.get("value") for e in result.entities if e.get("value")]
    except Exception as exc:  # noqa: BLE001
        logger.warning("video_apply entity linking failed: %s", exc)

    try:
        from app.alerting import evaluate as evaluate_alerts

        for al in evaluate_alerts(db, case, transcript=combined,
                                  entity_values=entity_values, mark_read=False):
            db.add(ActivityEvent(kind="alert", actor="watchlist", case_id=case.id,
                                 message=al.title + " — " + al.detail, meta={}))
    except Exception as exc:  # noqa: BLE001
        logger.warning("video_apply alert eval failed: %s", exc)

    db.add(ActivityEvent(
        kind="system", actor="media-fetch", case_id=case.id,
        message=(f"Видео скачано и проанализировано покадрово: {len(timeline)} сцен, "
                 f"{len(audio_markers)} аудио-сегментов, риск {result.risk_score}"),
        meta={},
    ))

    return {
        "status": "ok", "analysis_mode": analysis_mode,
        "risk_score": result.risk_score, "category": result.category,
        "severity": result.severity, "scenes": len(timeline),
        "audio_segments": len(audio_markers), "objects": len(detected_objects),
        "entities": entity_values, "frames_analyzed": vres.get("frames_analyzed", 0),
    }

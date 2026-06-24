"""Ручной ввод данных — добавление аккаунтов и постов/видео аналитиком.

Пост прогоняется через тот же конвейер анализа (app.pipeline.analyze), что и
автоматический сбор: извлекаются сущности, считается риск/категория, создаётся
кейс, поднимаются оповещения по спискам наблюдения и пишется событие активности.
"""
from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.alerting import evaluate as evaluate_alerts
from app.database import get_db
from app.models import Account, ActivityEvent, Case, Source, Video
from app.pipeline import analyze
from app.risk_engine import CATEGORY_KEYWORDS, detect_category
from app.providers import ner
from app.security.auth import require_role

logger = logging.getLogger("amw.manual")
router = APIRouter(tags=["manual"])

PLATFORMS = ["TikTok", "Instagram", "YouTube", "Telegram", "Facebook", "X"]


def _next_id(db: Session, model, prefix: str, width: int, sep: str) -> str:
    # Advisory-lock per prefix serialises id allocation across concurrent
    # requests in the same transaction (released on commit) — no duplicate PKs.
    from sqlalchemy import text as _text

    try:
        db.execute(_text("SELECT pg_advisory_xact_lock(hashtext(:p))"), {"p": prefix})
    except Exception:  # noqa: BLE001
        pass
    rows = db.query(model.id).filter(model.id.like(f"{prefix}%")).all()
    mx = -1
    for (rid,) in rows:
        try:
            mx = max(mx, int(rid.rsplit(sep, 1)[1]))
        except (ValueError, IndexError):
            continue
    return f"{prefix}{mx + 1:0{width}d}"


def _manual_source(db: Session) -> Source:
    src = db.get(Source, "src_manual")
    if src is None:
        src = Source(
            id="src_manual", platform="Manual", name="Ручной ввод аналитика",
            handle="manual", status="active", collected=0, flagged=0,
            last_run=datetime.utcnow(), created_at=datetime.utcnow(),
        )
        db.add(src)
        db.flush()
    return src


# ---------------------------------------------------------------------------
class AccountBody(BaseModel):
    username: str
    display_name: str | None = None
    platform: str = "TikTok"
    followers: int = 0
    country: str = ""
    city: str = ""
    verified: bool = False
    bio: str = ""


@router.post("/manual/account")
def create_account(
    body: AccountBody,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    username = body.username.strip().lstrip("@")
    if not username:
        raise HTTPException(400, "Укажите имя пользователя")
    existing = db.query(Account).filter(Account.username == username).first()
    if existing:
        return {"status": "exists", "id": existing.id, "username": existing.username}
    acc = Account(
        id=_next_id(db, Account, "acc_", 3, "_"),
        username=username,
        display_name=body.display_name or username,
        platform=body.platform if body.platform in PLATFORMS else "TikTok",
        followers=max(0, body.followers),
        avg_risk=0.0,
        verified=body.verified,
        country=body.country,
        city=body.city,
        bio=body.bio,
        created_at=datetime.utcnow(),
    )
    db.add(acc)
    db.add(ActivityEvent(kind="system", actor="manual", case_id=None,
                         message=f"Добавлен аккаунт @{acc.username} ({acc.platform}) вручную"))
    db.commit()
    return {"status": "created", "id": acc.id, "username": acc.username, "platform": acc.platform}


# ---------------------------------------------------------------------------
class PostBody(BaseModel):
    transcript: str                      # текст/субтитры/речь поста (обязательно)
    title: str | None = None
    platform: str = "TikTok"
    account_id: str | None = None        # привязать к существующему аккаунту
    username: str | None = None          # или создать/найти по нику
    url: str | None = None               # ссылка на оригинальный пост/видео
    views: int = 0
    likes: int = 0
    shares: int = 0
    duration_seconds: int = 45
    publish_date: str | None = None      # ISO; по умолчанию now
    city: str = ""
    country: str = ""


def _matched_manual_keywords(text: str, category: str) -> list[str]:
    lowered = text.lower()
    return [kw for kw in CATEGORY_KEYWORDS.get(category, []) if kw in lowered]


def _normalize_text_only_result(result, transcript: str, views: int) -> None:
    """Manual text input has no frames, OCR, subtitles or audio.

    The base demo pipeline creates deterministic mock media evidence for seeded
    videos. For manually pasted text that would be misleading, so keep only
    evidence that actually came from text/NER/pattern matching.
    """
    category, _hits = detect_category(transcript)
    matched = _matched_manual_keywords(transcript, category)
    has_text_signal = bool(matched or result.entities or result.indicators)

    result.timeline = []
    result.ocr_evidence = []
    result.detected_objects = []
    result.audio_markers = []
    result.subtitles = []

    if not has_text_signal:
        result.category = "No Fraud"
        result.risk_score = 5.0
        result.confidence = 88.0
        result.severity = "low"
        result.priority = "P4"
        result.breakdown = {
            "speech": 0.0,
            "audio": 0.0,
            "ocr": 0.0,
            "visual": 0.0,
            "metadata": 5.0 if views else 0.0,
            "network": 0.0,
        }
        result.risk_factors = []
        result.recommendations = [
            "Признаков финансового мошенничества не обнаружено. Кейс можно закрыть после быстрой ручной проверки."
        ]
        result.summary = (
            "В ручном текстовом вводе не обнаружены риск-фразы, контактные сущности, кошельки, ссылки или другие "
            "индикаторы финансового мошенничества. Визуальный анализ, OCR и аудиоанализ не выполнялись, потому что "
            "медиафайл не был передан."
        )
        result.verdict = (
            "ВЕРДИКТ: НИЗКИЙ РИСК — признаков финансового мошенничества в предоставленном тексте не обнаружено."
        )
        result.indicators = []
        return

    result.category = category
    speech = min(100.0, 28.0 + len(matched) * 16.0 + len(result.indicators) * 8.0 + len(result.entities) * 4.0)
    metadata = min(25.0, 5.0 + (views / 100_000.0) * 10.0) if views else 0.0
    score = min(100.0, speech * 0.72 + metadata * 0.12 + min(len(result.entities), 5) * 3.0)
    result.risk_score = round(score, 1)
    result.confidence = round(min(95.0, 45.0 + len(matched) * 8.0 + len(result.indicators) * 6.0 + len(result.entities) * 4.0), 1)
    result.severity = "high" if score >= 70 else "medium" if score >= 45 else "low"
    result.priority = "P2" if score >= 70 else "P3" if score >= 45 else "P4"
    result.breakdown = {
        "speech": round(speech, 1),
        "audio": 0.0,
        "ocr": 0.0,
        "visual": 0.0,
        "metadata": round(metadata, 1),
        "network": 0.0,
    }
    evidence = ", ".join(matched[:4]) if matched else "текстовые индикаторы"
    entities = [e.get("value") for e in result.entities if e.get("value")]
    entity_text = ", ".join(entities[:5]) if entities else "прямые контактные сущности не обнаружены"
    result.risk_factors = [
        {"channel": "speech", "weight": "medium", "detail": f"В тексте обнаружены признаки риска: {evidence}."}
    ]
    result.summary = (
        f"Ручной текстовый ввод содержит признаки категории «{category}» на основе текста: {evidence}. "
        "Визуальный анализ, OCR и аудиоанализ не выполнялись, потому что медиафайл не был передан. "
        f"Извлеченные разведданные: {entity_text}. При оценочном охвате {views:,} просмотров контент имеет "
        f"{result.severity} риск."
    )
    result.verdict = (
        f"ВЕРДИКТ: {result.severity.upper()} РИСК — оценка основана только на предоставленном тексте и извлеченных сущностях."
    )
    result.recommendations = [
        "Проверить текст и извлеченные сущности вручную.",
        "При наличии оригинального видео загрузить медиафайл или использовать анализ по ссылке для OCR/визуальной проверки.",
    ]


@router.post("/manual/post")
def create_post(
    body: PostBody,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    if not body.transcript.strip():
        raise HTTPException(400, "Добавьте текст/субтитры поста для анализа")

    # 1) Определяем аккаунт.
    account: Account | None = None
    if body.account_id:
        account = db.get(Account, body.account_id)
    if account is None and body.username:
        uname = body.username.strip().lstrip("@")
        account = db.query(Account).filter(Account.username == uname).first()
        if account is None:
            account = Account(
                id=_next_id(db, Account, "acc_", 3, "_"), username=uname or "manual_user",
                display_name=uname or "Ручной ввод", platform=body.platform, followers=0,
                avg_risk=0.0, verified=False, country=body.country, city=body.city,
                created_at=datetime.utcnow(),
            )
            db.add(account)
            db.flush()
    if account is None:
        account = db.query(Account).filter(Account.id == "acc_manual").first()
        if account is None:
            account = Account(
                id="acc_manual", username="manual_user", display_name="Ручной ввод",
                platform=body.platform, followers=0, avg_risk=0.0, verified=False,
                created_at=datetime.utcnow(),
            )
            db.add(account)
            db.flush()

    source = _manual_source(db)
    try:
        publish = datetime.fromisoformat(body.publish_date) if body.publish_date else datetime.utcnow()
    except ValueError:
        publish = datetime.utcnow()

    # 2) Создаём видео.
    vid_id = _next_id(db, Video, "vid_", 3, "_")
    video = Video(
        id=vid_id,
        title=(body.title or body.transcript[:60]).strip(),
        platform=body.platform,
        url=(body.url.strip() if body.url and body.url.strip() else f"https://manual/{vid_id}"),
        thumbnail_color="#1f2937",
        duration_seconds=max(5, body.duration_seconds),
        views=max(0, body.views),
        likes=max(0, body.likes),
        shares=max(0, body.shares),
        publish_date=publish,
        transcript=body.transcript.strip(),
        language="ru",
        analysis_status="analyzed",
        account_id=account.id,
        campaign_id=None,
        source_id=source.id,
    )
    db.add(video)
    db.flush()

    # 3) Прогон через конвейер анализа.
    result = analyze({
        "id": vid_id, "title": video.title, "transcript": video.transcript,
        "duration_seconds": video.duration_seconds, "views": video.views,
        "author": account.username,
    })
    _normalize_text_only_result(result, video.transcript, video.views)

    # Честная оценка через OpenAI (как для медиа): корректная категория/риск и
    # вариант «без признаков мошенничества» для безвредного текста.
    try:
        from app.providers import openai_llm

        if openai_llm.available():
            a = openai_llm.assess(video.transcript)
            if a.get("mode") == "real":
                result.category = a["category"]
                result.risk_score = a["risk"]
                result.severity = a["severity"]
                result.summary = a.get("summary") or result.summary
                result.indicators = [
                    {"name": i, "category": a["category"], "channel": "speech",
                     "severity": a["severity"], "matched_phrases": []}
                    for i in (a.get("indicators") or [])
                ]
                if not a.get("is_fraud"):
                    result.risk_score = min(result.risk_score, 20.0)
                    result.severity = "low"
                    result.priority = "P4"
                    result.breakdown = {k: result.risk_score for k in result.breakdown}
                    result.risk_factors = []
                    result.recommendations = [
                        "Признаков финансового мошенничества не обнаружено. Кейс можно закрыть."
                    ]
                    result.verdict = (
                        "ВЕРДИКТ: НИЗКИЙ РИСК — признаки финансового мошенничества не обнаружены. "
                        + (a.get("summary") or "")
                    )
                else:
                    result.verdict = (
                        f"ВЕРДИКТ: {result.severity.upper()} РИСК — «{result.category}». "
                        + (a.get("summary") or "")
                    )
    except Exception as exc:  # noqa: BLE001
        logger.warning("manual LLM assess failed: %s", exc)

    # Текстовый пост без медиа — не выдумываем покадровый таймлайн/OCR/аудио/субтитры.
    result.timeline = []
    result.ocr_evidence = []
    result.detected_objects = []
    result.audio_markers = []
    result.subtitles = []

    case_id = _next_id(db, Case, "CASE-2026-", 4, "-")
    case = Case(
        id=case_id, video_id=vid_id, risk_score=result.risk_score, confidence=result.confidence,
        category=result.category, status="open", priority=result.priority, severity=result.severity,
        summary=result.summary, verdict=result.verdict,
        risk_speech=result.breakdown["speech"], risk_audio=result.breakdown.get("audio", 0.0),
        risk_ocr=result.breakdown["ocr"],
        risk_visual=result.breakdown["visual"], risk_metadata=result.breakdown["metadata"],
        risk_network=result.breakdown["network"], timeline=result.timeline,
        ocr_evidence=result.ocr_evidence, detected_objects=result.detected_objects,
        risk_factors=result.risk_factors, recommendations=result.recommendations,
        subtitles=result.subtitles, audio_markers=result.audio_markers, indicators=result.indicators,
        analyst_verdict="unreviewed", source_id=source.id,
        city=body.city, country=body.country, latitude=0.0, longitude=0.0,
        created_at=datetime.utcnow(),
    )
    db.add(case)
    db.flush()

    # 4) Сущности + связи (реальный NER), оповещения, активность.
    entity_values: list[str] = []
    try:
        rel = ner.create_relationships(db, case_id, result.entities)
        entity_values = [e.get("value") for e in result.entities if e.get("value")]
        logger.info("manual post %s: entities %s", case_id, rel)
    except Exception as exc:  # noqa: BLE001
        logger.warning("manual entity linking failed: %s", exc)

    try:
        alerts = evaluate_alerts(db, case, transcript=video.transcript,
                                 entity_values=entity_values, mark_read=False)
        for al in alerts:
            db.add(ActivityEvent(kind="alert", actor="watchlist", case_id=case_id,
                                 message=al.title + " — " + al.detail, meta={}))
    except Exception as exc:  # noqa: BLE001
        logger.warning("manual alert eval failed: %s", exc)

    source.collected += 1
    source.flagged += 1 if result.risk_score >= 70 else 0
    source.last_run = datetime.utcnow()
    db.add(ActivityEvent(
        kind="ingest", actor="manual", case_id=case_id,
        message=f"Добавлен пост вручную ({result.category}) от @{account.username} → "
                f"{case_id}, риск {result.risk_score}",
        meta={"risk": result.risk_score, "category": result.category},
    ))

    # Пересчёт среднего риска аккаунта.
    scores = [c.risk_score for c in db.query(Case).join(Video, Video.id == Case.video_id)
              .filter(Video.account_id == account.id).all()]
    account.avg_risk = round(sum(scores) / len(scores), 1) if scores else result.risk_score

    db.commit()

    # Индекс манипуляции (если доступен модуль метрик).
    manipulation = None
    try:
        from app.intel_metrics import manipulation_index

        manipulation = manipulation_index(
            transcript=video.transcript, title=video.title or "", summary=result.summary,
            indicators=result.indicators, base_risk=result.risk_score,
        ).get("index")
    except Exception:  # noqa: BLE001
        manipulation = None

    return {
        "status": "ok",
        "case_id": case_id,
        "video_id": vid_id,
        "account_id": account.id,
        "username": account.username,
        "risk_score": result.risk_score,
        "manipulation_index": manipulation,
        "category": result.category,
        "severity": result.severity,
        "confidence": result.confidence,
        "entities": entity_values,
        "summary": result.summary,
    }

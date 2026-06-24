"""Загрузка медиафайлов (скриншоты/изображения/аудио/видео) и импорт по URL.

Файл/видео прогоняется через OpenAI Vision (изображения/кадры) и Whisper API
(аудио). Из распознанного текста (transcript_like/ocr_text/речь) + подписи
собирается transcript, который проходит тот же конвейер анализа
(app.pipeline.analyze), что и ручной ввод поста и автоматический сбор.
Создаётся Video + Case, извлекаются сущности, поднимаются оповещения, пишется
событие активности и пересчитывается средний риск аккаунта.

Два входа делят общий обработчик ``_process_media``:
  * ``POST /media/upload``      — загруженный файл (multipart).
  * ``POST /media/ingest-url``  — публичная ссылка TikTok/YouTube/Instagram;
    yt-dlp скачивает видео, дальше — тот же мультимодальный путь (API-only ASR).

Байты медиа НЕ сохраняются. Тяжёлые провайдеры (vision/whisper) вызываются
лениво и сами gated на наличие ключа — при fallback кейс всё равно создаётся.
"""
from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.alerting import evaluate as evaluate_alerts
from app.capabilities import env
from app.database import get_db
from app.models import Account, ActivityEvent, Case, Source, Video
from app.pipeline import analyze
from app.providers import ner
from app.security.auth import require_role

logger = logging.getLogger("amw.media")
router = APIRouter(tags=["media"])

PLATFORMS = ["TikTok", "Instagram", "YouTube", "Telegram", "Facebook", "X"]
# URL-импорт ограничен видео-площадками (то, что умеет скачать yt-dlp).
URL_PLATFORMS = ["TikTok", "Instagram", "YouTube"]


def _next_id(db: Session, model, prefix: str, width: int, sep: str) -> str:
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


def _upload_source(db: Session) -> Source:
    src = db.get(Source, "src_upload")
    if src is None:
        src = Source(
            id="src_upload", platform="Upload", name="Загрузка медиафайлов",
            handle="upload", status="active", collected=0, flagged=0,
            last_run=datetime.utcnow(), created_at=datetime.utcnow(),
        )
        db.add(src)
        db.flush()
    return src


def _ingest_source(db: Session) -> Source:
    """Источник для видео, импортированных по ссылке (отдельно от ручной загрузки)."""
    src = db.get(Source, "src_url")
    if src is None:
        src = Source(
            id="src_url", platform="URL", name="Импорт видео по ссылке",
            handle="url-ingest", status="active", collected=0, flagged=0,
            last_run=datetime.utcnow(), created_at=datetime.utcnow(),
        )
        db.add(src)
        db.flush()
    return src


def _resolve_account(db: Session, account_id: str | None, username: str | None,
                     platform: str) -> Account:
    account: Account | None = None
    if account_id:
        account = db.get(Account, account_id)
    if account is None and username:
        uname = username.strip().lstrip("@")
        if uname:
            account = db.query(Account).filter(Account.username == uname).first()
            if account is None:
                account = Account(
                    id=_next_id(db, Account, "acc_", 3, "_"), username=uname,
                    display_name=uname, platform=platform, followers=0,
                    avg_risk=0.0, verified=False, country="", city="",
                    created_at=datetime.utcnow(),
                )
                db.add(account)
                db.flush()
    if account is None:
        account = db.query(Account).filter(Account.id == "acc_upload").first()
        if account is None:
            account = Account(
                id="acc_upload", username="upload_user", display_name="Загрузка медиа",
                platform=platform, followers=0, avg_risk=0.0, verified=False,
                created_at=datetime.utcnow(),
            )
            db.add(account)
            db.flush()
    return account


_VIDEO_EXTS = (".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".mpeg", ".mpg")


def _is_video(filename: str, content_type: str) -> bool:
    ct = (content_type or "").lower()
    fn = (filename or "").lower()
    return ct.startswith("video/") or fn.endswith(_VIDEO_EXTS)


def _process_media(
    db: Session, *, data: bytes, filename: str, content_type: str, platform: str,
    username: str | None = None, account_id: str | None = None, title: str | None = None,
    caption: str | None = None, views: int = 0, likes: int = 0,
    media_url: str | None = None, source: Source | None = None, actor: str = "upload",
) -> dict:
    """Общий мультимодальный обработчик: байты → Vision/Whisper/Video → analyze →
    Case. Используется и загрузкой файла, и импортом по URL. Всегда возвращает dict."""
    try:
        platform = platform if platform in PLATFORMS else "TikTok"
        caption = (caption or "").strip()
        filename = (filename or "media").strip()
        content_type = (content_type or "").lower()

        # --- Распознавание содержимого через провайдеры (лениво, gated). ---
        vision_mode = "fallback"
        ocr_text = ""
        objects: list[str] = []
        brands: list[str] = []
        is_fake_payout = False
        qr_links: list[str] = []
        manipulation_notes = ""
        recognized = ""
        video_result: dict | None = None

        if content_type.startswith("image/"):
            try:
                from app.providers import vision

                mime = content_type or "image/png"
                res = vision.analyze_image(data, mime) if data else {"mode": "fallback"}
                vision_mode = res.get("mode", "fallback")
                ocr_text = (res.get("ocr_text") or "").strip()
                objects = list(res.get("objects") or [])
                brands = list(res.get("brands") or [])
                is_fake_payout = bool(res.get("is_fake_payout", False))
                manipulation_notes = (res.get("manipulation_notes") or "").strip()
                recognized = (res.get("transcript_like") or ocr_text or "").strip()
            except Exception as exc:  # noqa: BLE001
                logger.warning("media vision failed: %s", exc)

            # Independent pytesseract OCR — the authoritative on-screen text. Robust to the
            # vision LLM hallucinating (llava) or being unavailable; feeds risk_engine below.
            try:
                from app.providers import ocr as _ocr

                tess = _ocr.run_ocr_bytes(data) if data else ""
                if tess:
                    if vision_mode == "ollama":
                        # llava OCR is unreliable → trust tesseract for the on-screen text.
                        ocr_text = tess
                        recognized = tess
                    else:
                        if tess.lower() not in (ocr_text or "").lower():
                            ocr_text = (ocr_text + "\n" + tess).strip() if ocr_text else tess
                        recognized = (recognized + "\n" + tess).strip() if recognized else tess
            except Exception as exc:  # noqa: BLE001
                logger.warning("media ocr(image) failed: %s", exc)

            try:
                from app.providers import qrdecode

                qr_links = qrdecode.decode(data)
                if qr_links:
                    recognized = (recognized + "\n" + "\n".join(qr_links)).strip()
            except Exception as exc:  # noqa: BLE001
                logger.warning("media qr failed: %s", exc)
        elif content_type.startswith("audio/"):
            try:
                from app.providers import vision

                res = vision.transcribe_audio(data, filename) if data else {"mode": "fallback"}
                vision_mode = res.get("mode", "fallback")
                recognized = (res.get("text") or "").strip()
            except Exception as exc:  # noqa: BLE001
                logger.warning("media transcribe failed: %s", exc)
        # --- Видео (§6): нарезка кадров + аудио ASR + покадровый Vision/OCR/QR. ---
        elif _is_video(filename, content_type):
            try:
                from app.providers import video as _video

                vres = _video.analyze_video(data, filename) if data else {"mode": "fallback"}
                vision_mode = vres.get("mode", "fallback")
                video_result = vres
                ocr_text = (vres.get("ocr_text") or "").strip()
                objects = list(vres.get("objects") or [])
                brands = list(vres.get("brands") or [])
                qr_links = list(vres.get("qr_links") or [])
                is_fake_payout = bool(vres.get("is_fake_payout", False))
                recognized = "\n".join(
                    p for p in (vres.get("transcript") or "", ocr_text) if p
                ).strip()
            except Exception as exc:  # noqa: BLE001
                logger.warning("media video analyze failed: %s", exc)
        else:
            vision_mode = "fallback"

        # --- Сборка transcript. ---
        parts = [p for p in (recognized, caption) if p]
        transcript = "\n".join(parts).strip()
        if not transcript:
            transcript = f"Загруженный медиафайл: {filename}"

        # --- Аккаунт + источник. ---
        account = _resolve_account(db, account_id, username, platform)
        source = source if source is not None else _upload_source(db)

        # --- Создаём видео. ---
        vid_id = _next_id(db, Video, "vid_", 3, "_")
        vid_title = (title or caption or recognized or filename)[:60].strip() or filename
        is_audio = content_type.startswith("audio/")
        media_duration = int((video_result or {}).get("duration") or 0) or (45 if is_audio else 5)
        video = Video(
            id=vid_id,
            title=vid_title,
            platform=platform,
            url=media_url or f"https://upload/{vid_id}",
            thumbnail_color="#1f2937",
            duration_seconds=media_duration,
            views=max(0, views),
            likes=max(0, likes),
            shares=0,
            publish_date=datetime.utcnow(),
            transcript=transcript,
            language="ru",
            analysis_status="analyzed",
            account_id=account.id,
            campaign_id=None,
            source_id=source.id,
        )
        db.add(video)
        db.flush()

        # --- Прогон через конвейер анализа. ---
        result = analyze({
            "id": vid_id, "title": video.title, "transcript": video.transcript,
            "duration_seconds": video.duration_seconds, "views": video.views,
            "author": account.username,
        })

        # --- Честная оценка по тому, что РЕАЛЬНО увидел Vision (а не шаблон). ---
        vision_content = "\n".join(p for p in (recognized, caption, manipulation_notes) if p).strip()
        detected_objects = list(result.detected_objects or [])
        analysis_mode = "fallback"
        try:
            from app.providers import openai_llm

            if openai_llm.available() and (vision_content or objects):
                a = openai_llm.assess(vision_content or video.title, objects)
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
                    detected_objects = [
                        {"label": str(o), "confidence": 0.9, "source": "vision"} for o in objects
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
                        result.audio_markers = []
                        result.ocr_evidence = result.ocr_evidence if ocr_text else []
                    else:
                        result.verdict = (
                            f"ВЕРДИКТ: {result.severity.upper()} РИСК — «{result.category}». "
                            + (a.get("summary") or "")
                        )
        except Exception as exc:  # noqa: BLE001
            logger.warning("media assess failed: %s", exc)

        # Если LLM-оценка не сработала, но Vision дал объекты — добавим их.
        if analysis_mode != "real" and objects:
            existing = {o.get("label") for o in detected_objects if isinstance(o, dict)}
            for obj in objects:
                label = str(obj).strip()
                if label and label not in existing:
                    detected_objects.append({"label": label, "confidence": 0.9, "source": "vision"})
                    existing.add(label)

        # Бренды казино/букмекеров/платёжек — как обнаруженные доменные маркеры.
        existing_lbl = {o.get("label") for o in detected_objects if isinstance(o, dict)}
        for br in brands:
            lbl = f"Бренд: {str(br).strip()}"
            if str(br).strip() and lbl not in existing_lbl:
                detected_objects.append({"label": lbl, "confidence": 0.92, "source": "vision-brand"})
                existing_lbl.add(lbl)

        # Поддельный скриншот выплаты/баланса — сильная приманка гэмблинг/инвест-схем.
        if is_fake_payout:
            result.indicators = list(result.indicators or []) + [{
                "name": "Поддельный скриншот выплаты/баланса", "category": result.category,
                "channel": "visual", "severity": "high", "matched_phrases": [],
            }]
            if result.risk_score < 60:
                result.risk_score = 60.0
                result.severity = "high"

        # --- §6 Комбинированный анализ: совпадение визуальных и аудиопризнаков
        # повышает итоговую вероятность нарушения. ---
        if video_result:
            visual_fraud = bool(video_result.get("visual_fraud"))
            audio_present = bool((video_result.get("transcript") or "").strip())
            if visual_fraud and audio_present and result.risk_score >= 40:
                result.risk_score = min(100.0, round(result.risk_score + 12.0, 1))
                if result.risk_score >= 75:
                    result.severity = "critical"
                elif result.risk_score >= 60:
                    result.severity = "high"
                result.indicators = list(result.indicators or []) + [{
                    "name": "Совпадение визуальных и аудио-признаков (видео + речь)",
                    "category": result.category, "channel": "fusion",
                    "severity": "high", "matched_phrases": [],
                }]

        # Таймлайн/маркеры: для ВИДЕО — реальные сцены и аудио-сегменты.
        if video_result:
            result.timeline = list(video_result.get("scene_timeline") or [])
            result.audio_markers = [
                {"timestamp_seconds": m.get("timestamp_seconds", 0), "text": m.get("text", "")}
                for m in (video_result.get("audio_markers") or [])
            ]
            result.subtitles = []
            result.ocr_evidence = [
                {"text": ln.strip(), "confidence": 0.9, "frame": i}
                for i, ln in enumerate(ocr_text.splitlines()) if ln.strip()
            ][:20]
        else:
            result.timeline = []
            result.subtitles = []
            result.audio_markers = []
            if content_type.startswith("image/") and ocr_text:
                result.ocr_evidence = [
                    {"text": ln.strip(), "confidence": 0.9, "frame": 0}
                    for ln in ocr_text.splitlines() if ln.strip()
                ][:10]
            else:
                result.ocr_evidence = []

        # --- Текстовый порог риска (OCR/речь): обязательная защита от ложного 0% на
        # очевидном казино-скриншоте, когда vision-LLM галлюцинирует или недоступен.
        # Берём МАКСИМУМ из (LLM/визуал) и (лексический скан реального текста). ---
        try:
            from app.risk_engine import lexical_floor

            scan_text = "\n".join(
                p for p in (ocr_text, recognized, caption, manipulation_notes) if p
            )
            floor_risk, floor_cat, floor_terms = lexical_floor(scan_text)
            if floor_risk > (result.risk_score or 0.0):
                result.risk_score = floor_risk
                if floor_cat and result.category in (
                    "", "unknown", "Без признаков мошенничества", None
                ):
                    result.category = floor_cat
                result.breakdown["ocr"] = max(result.breakdown.get("ocr", 0.0), floor_risk)
                result.indicators = list(result.indicators or []) + [{
                    "name": "Текстовые маркеры (OCR): " + ", ".join(floor_terms[:6]),
                    "category": result.category, "channel": "ocr", "severity": "high",
                    "matched_phrases": floor_terms[:10],
                }]
                if not (result.recommendations or []):
                    result.recommendations = [
                        "Обнаружены текстовые признаки азартных игр/мошенничества — требуется проверка."
                    ]
                if not (result.verdict or "").strip() or "НИЗКИЙ" in (result.verdict or "").upper():
                    result.verdict = (
                        f"ВЕРДИКТ: {'КРИТИЧЕСКИЙ' if floor_risk >= 85 else 'ВЫСОКИЙ'} РИСК — "
                        f"«{result.category}». Текстовые маркеры на экране: "
                        + ", ".join(floor_terms[:6]) + "."
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning("lexical floor failed: %s", exc)

        # Детерминированная severity по итоговому риску (как в create_video_case).
        _rs = result.risk_score or 0
        result.severity = (
            "critical" if _rs >= 85 else "high" if _rs >= 70 else "medium" if _rs >= 50 else "low"
        )

        # WS4 — лицензированный/официальный рекламодатель: исключаем из нарушений,
        # но узел/связи в графе сохраняем.
        _case_status = "open"
        try:
            from app.collectors import check_licensed

            _lic = check_licensed(db, account.username, platform)
        except Exception:  # noqa: BLE001
            _lic = None
        if _lic:
            result.risk_score = min(result.risk_score or 0.0, 20.0)
            result.severity = "low"
            result.priority = "P4"
            result.risk_factors = []
            result.recommendations = [
                "Лицензированный рекламодатель — нарушение не фиксируется; узел сохранён в графе."
            ]
            result.verdict = (
                f"ЛЕГАЛЬНО — лицензировано (№{_lic['license_no']}, {_lic['license_issuer']}). "
                + (result.verdict or "")
            ).strip()
            _case_status = "closed"

        case_id = _next_id(db, Case, "CASE-2026-", 4, "-")
        case = Case(
            id=case_id, video_id=vid_id, risk_score=result.risk_score, confidence=result.confidence,
            category=result.category, status=_case_status, priority=result.priority, severity=result.severity,
            summary=result.summary, verdict=result.verdict,
            risk_speech=result.breakdown["speech"], risk_audio=result.breakdown.get("audio", 0.0),
            risk_ocr=result.breakdown["ocr"],
            risk_visual=result.breakdown["visual"], risk_metadata=result.breakdown["metadata"],
            risk_network=result.breakdown["network"], timeline=result.timeline,
            ocr_evidence=result.ocr_evidence, detected_objects=detected_objects,
            risk_factors=result.risk_factors, recommendations=result.recommendations,
            subtitles=result.subtitles, audio_markers=result.audio_markers, indicators=result.indicators,
            analyst_verdict="unreviewed", source_id=source.id,
            city="", country="", latitude=0.0, longitude=0.0,
            created_at=datetime.utcnow(),
        )
        db.add(case)
        db.flush()

        # --- Перцептивный хеш для детекции перезаливов (изображения). ---
        try:
            from app.models_media import MediaHash
            from app.providers import phash as _phash

            if content_type.startswith("image/") and data:
                ph = _phash.phash(data)
                if ph:
                    db.add(MediaHash(video_id=vid_id, case_id=case_id, phash=ph, kind="image"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("media phash store failed: %s", exc)

        # --- Сущности + связи (реальный NER), оповещения, активность. ---
        entity_values: list[str] = []
        try:
            ner.create_relationships(db, case_id, result.entities)
            entity_values = [e.get("value") for e in result.entities if e.get("value")]
        except Exception as exc:  # noqa: BLE001
            logger.warning("media entity linking failed: %s", exc)

        try:
            alerts = evaluate_alerts(db, case, transcript=video.transcript,
                                     entity_values=entity_values, mark_read=False)
            for al in alerts:
                db.add(ActivityEvent(kind="alert", actor="watchlist", case_id=case_id,
                                     message=al.title + " — " + al.detail, meta={}))
        except Exception as exc:  # noqa: BLE001
            logger.warning("media alert eval failed: %s", exc)

        source.collected += 1
        source.flagged += 1 if result.risk_score >= 70 else 0
        source.last_run = datetime.utcnow()
        _verb = "Импортировано видео по ссылке" if actor == "url-ingest" else "Загружен медиафайл"
        db.add(ActivityEvent(
            kind="ingest", actor=actor, case_id=case_id,
            message=f"{_verb} «{filename}» ({result.category}) от "
                    f"@{account.username} → {case_id}, риск {result.risk_score}",
            meta={"risk": result.risk_score, "category": result.category,
                  "vision_mode": vision_mode, "url": media_url or ""},
        ))

        # --- Пересчёт среднего риска аккаунта. ---
        scores = [c.risk_score for c in db.query(Case).join(Video, Video.id == Case.video_id)
                  .filter(Video.account_id == account.id).all()]
        account.avg_risk = round(sum(scores) / len(scores), 1) if scores else result.risk_score

        db.commit()

        summary = result.summary
        if analysis_mode != "real" and manipulation_notes:
            summary = (summary + " " if summary else "") + manipulation_notes

        return {
            "status": "ok",
            "case_id": case_id,
            "platform": platform,
            "verdict": result.verdict,
            "video_id": vid_id,
            "account_id": account.id,
            "username": account.username,
            "risk_score": result.risk_score,
            "category": result.category,
            "severity": result.severity,
            "confidence": result.confidence,
            "vision_mode": vision_mode,
            "analysis_mode": analysis_mode,
            "ocr_text": ocr_text,
            "objects": objects,
            "brands": brands,
            "qr_links": qr_links,
            "is_fake_payout": is_fake_payout,
            "entities": entity_values,
            "summary": summary,
            "transcript": transcript[:2000],
            "risk_breakdown": {
                "speech": result.breakdown.get("speech", 0.0),
                "audio": result.breakdown.get("audio", 0.0),
                "ocr": result.breakdown.get("ocr", 0.0),
                "visual": result.breakdown.get("visual", 0.0),
                "metadata": result.breakdown.get("metadata", 0.0),
                "network": result.breakdown.get("network", 0.0),
            },
            "media_kind": "video" if video_result else ("audio" if is_audio else "image"),
            "video": {
                "frames_analyzed": video_result.get("frames_analyzed", 0),
                "scenes": len(video_result.get("scene_timeline") or []),
                "audio_segments": len(video_result.get("audio_markers") or []),
                "duration": video_result.get("duration", 0.0),
                "has_transcript": bool((video_result.get("transcript") or "").strip()),
            } if video_result else None,
        }
    except Exception as exc:  # noqa: BLE001
        logger.exception("media processing failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return {
            "status": "error", "error": str(exc)[:200], "case_id": None, "risk_score": 0,
            "category": "unknown", "severity": "low", "vision_mode": "fallback",
            "ocr_text": "", "objects": [], "summary": "Не удалось обработать медиа.",
        }


@router.post("/media/upload")
async def upload_media(
    file: UploadFile = File(...),
    platform: str = Form("TikTok"),
    username: str | None = Form(None),
    account_id: str | None = Form(None),
    title: str | None = Form(None),
    caption: str | None = Form(None),
    views: int = Form(0),
    likes: int = Form(0),
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    """Принимает медиафайл, анализирует его и создаёт кейс. Всегда HTTP 200."""
    filename = (file.filename or "upload").strip()
    content_type = (file.content_type or "").lower()
    try:
        data = await file.read()
    except Exception as exc:  # noqa: BLE001
        logger.warning("media upload read failed: %s", exc)
        data = b""
    return _process_media(
        db, data=data, filename=filename, content_type=content_type, platform=platform,
        username=username, account_id=account_id, title=title, caption=caption,
        views=views, likes=likes, actor="upload",
    )


class UrlIngestBody(BaseModel):
    url: str
    platform: str = "TikTok"
    username: str | None = None
    account_id: str | None = None
    title: str | None = None
    caption: str | None = None


@router.post("/media/ingest-url")
def ingest_url(
    body: UrlIngestBody,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    """Импорт публичного видео по ссылке (TikTok/YouTube/Instagram) → скачивание
    через yt-dlp → тот же мультимодальный конвейер (ASR через Whisper API). Всегда
    HTTP 200; при невозможности скачать — status=error без падения."""
    from app.providers import media_fetch

    url = (body.url or "").strip()
    platform = body.platform if body.platform in URL_PLATFORMS else "TikTok"
    if not media_fetch.is_fetchable(url):
        return {"status": "error", "case_id": None,
                "error": "Нужна публичная http(s)-ссылка на видео.", "url": url}
    if not media_fetch.available():
        return {"status": "error", "case_id": None,
                "error": "Загрузчик видео недоступен (yt-dlp/ffmpeg)."}

    # Cost-guard: дневной лимит на число обработанных по ссылке видео (API-расходы).
    cap = int(env("VIDEO_DAILY_CAP", "50") or "50")
    today = datetime.utcnow()
    midnight = datetime(today.year, today.month, today.day)
    used = (
        db.query(Video)
        .filter(Video.source_id == "src_url", Video.publish_date >= midnight)
        .count()
    )
    if used >= cap:
        return {"status": "error", "case_id": None,
                "error": f"Достигнут дневной лимит обработки видео по ссылке ({cap})."}

    # Скачиваем небольшим разрешением, кап 50MB (≈ короткий ролик; держит ASR/Vision дёшево).
    data = media_fetch.download(url, max_seconds=180, max_mb=50)
    if not data:
        return {"status": "error", "case_id": None, "url": url,
                "error": "Не удалось скачать видео (приватное / гео-блок / таймаут / >50MB)."}

    source = _ingest_source(db)
    res = _process_media(
        db, data=data, filename="video.mp4", content_type="video/mp4", platform=platform,
        username=body.username, account_id=body.account_id, title=body.title,
        caption=body.caption, media_url=url, source=source, actor="url-ingest",
    )
    res["url"] = url
    res["bytes_downloaded"] = len(data)
    return res

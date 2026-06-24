"""Экспорт кейса единым архивом — GET /cases/{id}/bundle.zip.

Формирует ZIP в памяти со следующими файлами:
  - report.pdf    — PDF-отчёт (переиспользует генератор из app.routers.reports);
  - case.json     — полные данные кейса (поля Case + видео + аккаунт + сущности + индикаторы);
  - graph.json    — граф связей из app.graph_builder.build_graph(case_id=...);
  - evidence.txt  — текстовые доказательства: таймлайн + OCR + транскрипт.

Имя архива: {case_id}-bundle.zip. Все ошибки -> graceful JSON HTTP 200.
"""
from __future__ import annotations

import io
import json
import logging
import zipfile
from datetime import datetime

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.graph_builder import build_graph
from app.models import Account, Case, CaseEntity, Entity, Video

logger = logging.getLogger("amw.export_bundle")
router = APIRouter(tags=["export"])


def _json_default(obj):
    if isinstance(obj, datetime):
        return obj.isoformat()
    return str(obj)


def _build_report_pdf(case_id: str, db: Session) -> bytes | None:
    """Строит PDF-отчёт, переиспользуя генератор из app.routers.reports."""
    try:
        from app.routers.reports import build_report_pdf

        buf = build_report_pdf(case_id, db)
        buf.seek(0)
        return buf.read()
    except Exception as exc:  # noqa: BLE001
        logger.warning("bundle: не удалось построить PDF для %s: %s", case_id, exc)
    return None


def _case_dict(case: Case, video: Video | None, account: Account | None,
               entities: list[Entity]) -> dict:
    return {
        "case": {
            "id": case.id,
            "video_id": case.video_id,
            "risk_score": case.risk_score,
            "confidence": case.confidence,
            "category": case.category,
            "status": case.status,
            "priority": case.priority,
            "severity": case.severity,
            "summary": case.summary,
            "verdict": case.verdict,
            "risk_breakdown": {
                "speech": case.risk_speech,
                "ocr": case.risk_ocr,
                "visual": case.risk_visual,
                "metadata": case.risk_metadata,
                "network": case.risk_network,
            },
            "timeline": case.timeline or [],
            "ocr_evidence": case.ocr_evidence or [],
            "detected_objects": case.detected_objects or [],
            "risk_factors": case.risk_factors or [],
            "recommendations": case.recommendations or [],
            "subtitles": case.subtitles or [],
            "audio_markers": case.audio_markers or [],
            "indicators": case.indicators or [],
            "assignee": case.assignee,
            "analyst_verdict": case.analyst_verdict,
            "review_notes": case.review_notes,
            "reviewed_at": case.reviewed_at,
            "source_id": case.source_id,
            "city": case.city,
            "country": case.country,
            "latitude": case.latitude,
            "longitude": case.longitude,
            "created_at": case.created_at,
            "updated_at": case.updated_at,
        },
        "video": None if video is None else {
            "id": video.id,
            "title": video.title,
            "platform": video.platform,
            "url": video.url,
            "duration_seconds": video.duration_seconds,
            "views": video.views,
            "likes": video.likes,
            "shares": video.shares,
            "publish_date": video.publish_date,
            "transcript": video.transcript,
            "language": video.language,
            "analysis_status": video.analysis_status,
            "account_id": video.account_id,
            "campaign_id": video.campaign_id,
            "source_id": video.source_id,
        },
        "account": None if account is None else {
            "id": account.id,
            "username": account.username,
            "display_name": account.display_name,
            "platform": account.platform,
            "followers": account.followers,
            "avg_risk": account.avg_risk,
            "verified": account.verified,
            "country": account.country,
            "city": account.city,
            "bio": account.bio,
            "created_at": account.created_at,
        },
        "entities": [
            {
                "id": e.id,
                "type": e.type,
                "value": e.value,
                "risk": e.risk,
                "notes": e.notes,
                "first_seen": e.first_seen,
                "last_seen": e.last_seen,
            }
            for e in entities
        ],
        "indicators": case.indicators or [],
    }


def _evidence_text(case: Case, video: Video | None, account: Account | None) -> str:
    lines: list[str] = []
    lines.append(f"ДОКАЗАТЕЛЬСТВА ПО КЕЙСУ {case.id}")
    lines.append("=" * 60)
    lines.append(f"Категория: {case.category}")
    lines.append(f"Уровень риска: {case.risk_score}/100  Серьёзность: {case.severity}")
    if account:
        lines.append(f"Автор: @{account.username} ({account.platform})")
    if video:
        lines.append(f"Видео: {video.title}")
        lines.append(f"Просмотры: {video.views}  Лайки: {video.likes}  Репосты: {video.shares}")
    lines.append("")

    lines.append("ХРОНОЛОГИЯ (ТАЙМЛАЙН)")
    lines.append("-" * 60)
    timeline = case.timeline or []
    if timeline:
        for item in timeline:
            flag = "  [ОТМЕЧЕНО]" if item.get("flagged") else ""
            lines.append(f"[{item.get('label', '')}] {item.get('text', '')}{flag}")
    else:
        lines.append("Нет данных.")
    lines.append("")

    lines.append("ТЕКСТ НА ЭКРАНЕ (OCR)")
    lines.append("-" * 60)
    ocr = case.ocr_evidence or []
    if ocr:
        for o in ocr:
            conf = int(float(o.get("confidence", 0)) * 100)
            lines.append(f"- {o.get('text', '')} (достоверность {conf}%)")
    else:
        lines.append("Не обнаружено.")
    lines.append("")

    lines.append("ОБНАРУЖЕННЫЕ ОБЪЕКТЫ")
    lines.append("-" * 60)
    objs = case.detected_objects or []
    lines.append(", ".join(o.get("label", "") for o in objs) if objs else "Не обнаружено.")
    lines.append("")

    lines.append("ТРАНСКРИПТ / СУБТИТРЫ")
    lines.append("-" * 60)
    lines.append((video.transcript if video and video.transcript else "Нет транскрипта."))
    lines.append("")

    lines.append("РЕКОМЕНДАЦИИ")
    lines.append("-" * 60)
    recs = case.recommendations or []
    if recs:
        for r in recs:
            lines.append(f"• {r}")
    else:
        lines.append("Нет рекомендаций.")

    return "\n".join(lines)


@router.get("/cases/{case_id}/bundle.zip")
def case_bundle(case_id: str, db: Session = Depends(get_db)):
    """Возвращает ZIP-архив со всеми материалами по кейсу."""
    case = db.get(Case, case_id)
    if case is None:
        return JSONResponse(
            status_code=200,
            content={"status": "error", "message": f"Кейс {case_id} не найден."},
        )

    try:
        video = db.get(Video, case.video_id)
        account = db.get(Account, video.account_id) if video else None
        entities = (
            db.query(Entity)
            .join(CaseEntity, CaseEntity.entity_id == Entity.id)
            .filter(CaseEntity.case_id == case_id)
            .all()
        )

        # graph.json
        try:
            nodes, edges = build_graph(limit=1, db=db, case_id=case_id)
            graph_payload = {
                "nodes": [n.model_dump() if hasattr(n, "model_dump") else dict(n) for n in nodes],
                "edges": [e.model_dump() if hasattr(e, "model_dump") else dict(e) for e in edges],
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning("bundle: граф для %s недоступен: %s", case_id, exc)
            graph_payload = {"nodes": [], "edges": [], "error": "Граф недоступен."}

        case_payload = _case_dict(case, video, account, entities)
        evidence = _evidence_text(case, video, account)
        pdf_bytes = _build_report_pdf(case_id, db)

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            if pdf_bytes:
                zf.writestr("report.pdf", pdf_bytes)
            else:
                zf.writestr(
                    "report.txt",
                    "PDF-отчёт недоступен (модуль генерации отчётов вернул ошибку).\n",
                )
            zf.writestr(
                "case.json",
                json.dumps(case_payload, ensure_ascii=False, indent=2, default=_json_default),
            )
            zf.writestr(
                "graph.json",
                json.dumps(graph_payload, ensure_ascii=False, indent=2, default=_json_default),
            )
            zf.writestr("evidence.txt", evidence)

        buf.seek(0)
        return StreamingResponse(
            buf,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{case_id}-bundle.zip"'},
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("bundle: ошибка формирования архива %s", case_id)
        return JSONResponse(
            status_code=200,
            content={
                "status": "error",
                "message": f"Не удалось сформировать архив: {exc}",
            },
        )

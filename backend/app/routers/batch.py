"""Пакетный импорт постов/видео — создание множества кейсов за один вызов.

Принимает либо JSON {items:[{platform,username?,title?,transcript,views?,likes?}]},
либо multipart CSV-файл с колонками platform,username,title,transcript,views,likes.
Каждый элемент проходит ровно через тот же конвейер, что и ручной ввод
(app.routers.manual.create_post): анализ -> Case + NER + оповещения + событие.
Возвращает {created:[case_id...], failed:int, total}. Лимит — 200 элементов.
"""
from __future__ import annotations

import csv
import io
import logging

from fastapi import APIRouter, Depends, File, Request, UploadFile
from sqlalchemy.orm import Session

from app.database import get_db
from app.routers.manual import PostBody, create_post
from app.security.auth import require_role

logger = logging.getLogger("amw.batch")
router = APIRouter(tags=["batch"])

MAX_ITEMS = 200


def _to_int(value, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(float(str(value).replace(" ", "").replace(",", "")))
    except (ValueError, TypeError):
        return default


def _build_post_body(raw: dict) -> PostBody | None:
    """Собирает PostBody из сырого словаря; None — если нет транскрипта."""
    transcript = str(raw.get("transcript") or raw.get("text") or "").strip()
    if not transcript:
        return None
    username = raw.get("username") or raw.get("account") or None
    if username is not None:
        username = str(username).strip() or None
    return PostBody(
        transcript=transcript,
        title=(str(raw["title"]).strip() if raw.get("title") else None),
        platform=str(raw.get("platform") or "TikTok").strip() or "TikTok",
        username=username,
        views=_to_int(raw.get("views")),
        likes=_to_int(raw.get("likes")),
        shares=_to_int(raw.get("shares")),
    )


def _parse_csv(data: bytes) -> list[dict]:
    text = data.decode("utf-8-sig", errors="replace")
    # Автоопределение разделителя (, или ;).
    sample = text[:4096]
    delimiter = ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    rows: list[dict] = []
    for row in reader:
        # Нормализуем ключи к нижнему регистру без пробелов.
        rows.append({(k or "").strip().lower(): v for k, v in row.items()})
    return rows


@router.post("/manual/batch")
async def batch_import(
    request: Request,
    file: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    """Пакетное создание кейсов из JSON или CSV."""
    items: list[dict] = []
    try:
        if file is not None:
            content = await file.read()
            items = _parse_csv(content)
        else:
            try:
                payload = await request.json()
            except Exception:  # noqa: BLE001
                payload = None
            if isinstance(payload, dict):
                items = payload.get("items") or []
            elif isinstance(payload, list):
                items = payload
            if not isinstance(items, list):
                items = []
    except Exception as exc:  # noqa: BLE001
        logger.warning("batch: не удалось разобрать входные данные: %s", exc)
        return {
            "status": "error",
            "created": [],
            "failed": 0,
            "total": 0,
            "message": "Не удалось разобрать входные данные. Ожидается JSON {items:[...]} или CSV-файл.",
        }

    total = len(items)
    if total == 0:
        return {
            "status": "ok",
            "created": [],
            "failed": 0,
            "total": 0,
            "message": "Нет элементов для импорта.",
        }

    truncated = total > MAX_ITEMS
    if truncated:
        logger.info("batch: получено %d элементов, обрабатываем первые %d", total, MAX_ITEMS)
        items = items[:MAX_ITEMS]

    created: list[str] = []
    failed = 0
    processed = total if not truncated else MAX_ITEMS

    for idx, raw in enumerate(items, start=1):
        if not isinstance(raw, dict):
            failed += 1
            continue
        body = _build_post_body(raw)
        if body is None:
            failed += 1
            logger.info("batch: элемент %d/%d пропущен (нет транскрипта)", idx, processed)
            continue
        try:
            # Переиспользуем единый конвейер ручного ввода.
            result = create_post(body, db=db)
            case_id = result.get("case_id") if isinstance(result, dict) else None
            if case_id:
                created.append(case_id)
                logger.info("batch: %d/%d создан кейс %s (риск %s)",
                            idx, processed, case_id, result.get("risk_score"))
            else:
                failed += 1
        except Exception as exc:  # noqa: BLE001
            failed += 1
            db.rollback()
            logger.warning("batch: элемент %d/%d не обработан: %s", idx, processed, exc)

    message = f"Импортировано кейсов: {len(created)}, ошибок: {failed}, всего получено: {total}."
    if truncated:
        message += f" Обработаны первые {MAX_ITEMS} (лимит за один вызов)."

    return {
        "status": "ok",
        "created": created,
        "failed": failed,
        "total": total,
        "processed": processed,
        "message": message,
    }

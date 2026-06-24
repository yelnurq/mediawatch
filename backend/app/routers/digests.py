"""Роутер дайджестов и уведомлений (additive).

Эндпоинты:
  * GET  /digests           — список дайджестов (новые сверху).
  * GET  /digests/{id}      — один дайджест.
  * POST /digests/run       — синхронно сгенерировать и вернуть дайджест.
  * POST /notify/test       — отправить тестовое уведомление во все каналы.
  * GET  /notify/status     — какие каналы настроены (telegram/email/webhook).

Все ошибки обрабатываются graceful — возвращается JSON c HTTP 200.
Все пользовательские строки на русском языке.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.auth import require_role

# Импорт модели регистрирует таблицу digests в metadata.
from app.models_digest import Digest

logger = logging.getLogger("amw.routers.digests")

router = APIRouter(tags=["digests"])


def _serialize(d: Digest) -> dict[str, Any]:
    return {
        "id": d.id,
        "title": d.title,
        "body": d.body,
        "period_start": d.period_start.isoformat() if d.period_start else None,
        "period_end": d.period_end.isoformat() if d.period_end else None,
        "stats": d.stats or {},
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


# ---------------------------------------------------------------------------
# Дайджесты
# ---------------------------------------------------------------------------
@router.get("/digests")
def list_digests(limit: int = 50, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Список дайджестов (новые сверху)."""
    try:
        rows = (
            db.query(Digest)
            .order_by(Digest.created_at.desc())
            .limit(max(1, min(limit, 200)))
            .all()
        )
        return {"ok": True, "items": [_serialize(r) for r in rows]}
    except Exception as exc:  # noqa: BLE001
        logger.warning("list_digests failed: %s", exc)
        return {"ok": False, "items": [], "detail": f"Ошибка: {str(exc)[:200]}"}


@router.get("/digests/{digest_id}")
def get_digest(digest_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Получить один дайджест по идентификатору."""
    try:
        d = db.get(Digest, digest_id)
        if d is None:
            return {"ok": False, "detail": "Дайджест не найден"}
        return {"ok": True, "digest": _serialize(d)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("get_digest failed: %s", exc)
        return {"ok": False, "detail": f"Ошибка: {str(exc)[:200]}"}


@router.post("/digests/run")
def run_digest(
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
) -> dict[str, Any]:
    """Синхронно сгенерировать дайджест и вернуть его."""
    try:
        from app.tasks_digest import generate_digest

        result = generate_digest()
        digest_id = result.get("id")
        if not digest_id:
            return {
                "ok": False,
                "detail": "Не удалось сгенерировать дайджест",
                "error": result.get("error"),
            }
        d = db.get(Digest, digest_id)
        if d is None:
            return {"ok": False, "detail": "Дайджест не найден после генерации"}
        return {"ok": True, "digest": _serialize(d)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("run_digest failed: %s", exc)
        return {"ok": False, "detail": f"Ошибка генерации: {str(exc)[:200]}"}


# ---------------------------------------------------------------------------
# Уведомления
# ---------------------------------------------------------------------------
@router.post("/notify/test")
def notify_test(
    user: dict = Depends(require_role("admin")),
) -> dict[str, Any]:
    """Отправить тестовое уведомление во все настроенные каналы."""
    try:
        from app import notify

        results = notify.notify_all(
            "Тестовое уведомление AI Media Watch",
            "Это проверочное сообщение системы оповещений AI Media Watch. "
            "Если вы его получили — канал настроен корректно.",
            meta={"type": "test"},
        )
        return {"ok": True, "results": results, "channels": notify.channel_status()}
    except Exception as exc:  # noqa: BLE001
        logger.warning("notify_test failed: %s", exc)
        return {"ok": False, "detail": f"Ошибка: {str(exc)[:200]}", "results": []}


@router.get("/notify/status")
def notify_status() -> dict[str, Any]:
    """Какие каналы уведомлений настроены."""
    try:
        from app import notify

        return {"ok": True, "channels": notify.channel_status()}
    except Exception as exc:  # noqa: BLE001
        logger.warning("notify_status failed: %s", exc)
        return {
            "ok": False,
            "detail": f"Ошибка: {str(exc)[:200]}",
            "channels": {"telegram": False, "email": False, "webhook": False},
        }

"""Celery-задачи дайджеста и оповещений (additive).

Две задачи:
  * ``app.tasks_digest.generate_digest`` — собирает активность за последние 24ч
    и сохраняет русский дайджест (через openai_llm.chat с детерминированным
    fallback).
  * ``app.tasks_digest.scan_and_notify`` — находит свежие критические алерты и
    высокорисковые кейсы, по которым ещё не слали уведомление, и рассылает их
    через notify_all.

Состояние «уже уведомлено» хранится в key-value таблице ``app_settings`` —
никакие существующие таблицы не изменяются.

Все пользовательские строки на русском языке. Любые сбои обрабатываются
graceful — задачи не должны падать в продакшене.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.celery_app import celery
from app.config import settings
from app.database import SessionLocal

logger = logging.getLogger("amw.tasks_digest")

# Префикс ключа в app_settings, помечающий отправленные уведомления.
_NOTIFIED_PREFIX = "notified:"


# ---------------------------------------------------------------------------
# Вспомогательное: пометки «уже уведомлено» в app_settings (additive)
# ---------------------------------------------------------------------------
def _is_notified(db: Session, key: str) -> bool:
    try:
        from app.models import AppSetting

        row = db.get(AppSetting, _NOTIFIED_PREFIX + key)
        return row is not None
    except Exception:  # noqa: BLE001
        return False


def _mark_notified(db: Session, key: str) -> None:
    try:
        from app.models import AppSetting

        full = _NOTIFIED_PREFIX + key
        if db.get(AppSetting, full) is None:
            db.add(AppSetting(key=full, value=datetime.utcnow().isoformat()))
    except Exception as exc:  # noqa: BLE001
        logger.warning("_mark_notified failed: %s", exc)


# ---------------------------------------------------------------------------
# Сбор статистики за период
# ---------------------------------------------------------------------------
def _collect_stats(db: Session, since: datetime) -> dict:
    """Собрать показатели активности за период [since, now]."""
    stats: dict = {
        "new_cases": 0,
        "critical_cases": 0,
        "new_networks": 0,
        "new_alerts": 0,
        "top_categories": [],
        "critical_titles": [],
        "network_names": [],
    }
    try:
        from app.models import Alert, Campaign, Case

        new_cases = db.query(Case).filter(Case.created_at >= since).all()
        stats["new_cases"] = len(new_cases)

        critical = [
            c
            for c in new_cases
            if (c.severity == "critical") or (c.risk_score or 0) >= 85.0
        ]
        stats["critical_cases"] = len(critical)
        stats["critical_titles"] = [
            (c.video.title if c.video else c.id) for c in critical[:10]
        ]

        # Растущие категории (по числу новых кейсов).
        cat_counts: dict[str, int] = {}
        for c in new_cases:
            cat_counts[c.category or "Прочее"] = cat_counts.get(c.category or "Прочее", 0) + 1
        stats["top_categories"] = sorted(
            ({"category": k, "count": v} for k, v in cat_counts.items()),
            key=lambda x: x["count"],
            reverse=True,
        )[:5]

        # Новые сети/кампании.
        new_networks = (
            db.query(Campaign).filter(Campaign.first_seen >= since).all()
        )
        stats["new_networks"] = len(new_networks)
        stats["network_names"] = [n.name for n in new_networks[:10]]

        # Новые алерты.
        new_alerts = db.query(Alert).filter(Alert.created_at >= since).all()
        stats["new_alerts"] = len(new_alerts)
    except Exception as exc:  # noqa: BLE001
        logger.warning("_collect_stats failed: %s", exc)
    return stats


# ---------------------------------------------------------------------------
# Формирование текста дайджеста
# ---------------------------------------------------------------------------
def _fallback_body(stats: dict, since: datetime, now: datetime) -> str:
    """Детерминированный русский текст дайджеста (без LLM)."""
    lines: list[str] = []
    lines.append(
        f"Аналитический дайджест за период "
        f"{since.strftime('%d.%m.%Y %H:%M')} — {now.strftime('%d.%m.%Y %H:%M')}."
    )
    lines.append("")
    lines.append(f"Новых дел: {stats.get('new_cases', 0)}.")
    lines.append(f"Критических дел: {stats.get('critical_cases', 0)}.")
    lines.append(f"Новых мошеннических сетей: {stats.get('new_networks', 0)}.")
    lines.append(f"Новых алертов: {stats.get('new_alerts', 0)}.")

    cats = stats.get("top_categories") or []
    if cats:
        lines.append("")
        lines.append("Топ растущих категорий:")
        for c in cats:
            lines.append(f"  • {c['category']}: {c['count']} дел.")

    nets = stats.get("network_names") or []
    if nets:
        lines.append("")
        lines.append("Новые сети: " + ", ".join(nets) + ".")

    crit = stats.get("critical_titles") or []
    if crit:
        lines.append("")
        lines.append("Критические дела:")
        for t in crit:
            lines.append(f"  • {t}")

    if (
        not stats.get("new_cases")
        and not stats.get("new_alerts")
        and not stats.get("new_networks")
    ):
        lines.append("")
        lines.append("Значимой активности за период не зафиксировано.")
    return "\n".join(lines)


def _llm_body(stats: dict, fallback: str) -> str:
    """Попытаться получить связное русское резюме через LLM; иначе fallback."""
    try:
        from app.providers import openai_llm

        if not openai_llm.available():
            return fallback
        system = (
            "Ты — старший аналитик платформы мониторинга мошеннического контента. "
            "Составь краткое деловое резюме на русском языке (5-8 предложений) по "
            "приведённой статистике за последние 24 часа. Без выдумок: используй "
            "только переданные цифры. Подчеркни критические дела и новые сети."
        )
        import json as _json

        user = "Статистика за период (JSON):\n" + _json.dumps(
            stats, ensure_ascii=False
        )
        r = openai_llm.chat(system, user, temperature=0.3, max_tokens=700)
        if r.get("mode") == "real" and r.get("text", "").strip():
            return r["text"].strip() + "\n\n---\n" + fallback
    except Exception as exc:  # noqa: BLE001
        logger.warning("_llm_body failed: %s", exc)
    return fallback


# ---------------------------------------------------------------------------
# Задача: генерация дайджеста
# ---------------------------------------------------------------------------
@celery.task(name="app.tasks_digest.generate_digest")
def generate_digest() -> dict:
    """Собрать активность за последние 24ч и сохранить Digest. Возвращает {id}."""
    db = SessionLocal()
    try:
        from app.models_digest import Digest

        now = datetime.utcnow()
        since = now - timedelta(hours=24)
        stats = _collect_stats(db, since)
        fallback = _fallback_body(stats, since, now)
        body = _llm_body(stats, fallback)

        title = (
            f"Дайджест за {since.strftime('%d.%m.%Y')} — "
            f"{now.strftime('%d.%m.%Y')}"
        )
        digest = Digest(
            title=title,
            body=body,
            period_start=since,
            period_end=now,
            stats=stats,
        )
        db.add(digest)
        db.commit()
        db.refresh(digest)
        return {"id": digest.id}
    except Exception as exc:  # noqa: BLE001
        logger.warning("generate_digest failed: %s", exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return {"id": None, "error": str(exc)[:200]}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Задача: сканировать и оповестить
# ---------------------------------------------------------------------------
@celery.task(name="app.tasks_digest.scan_and_notify")
def scan_and_notify() -> dict:
    """Найти свежие критические алерты и высокорисковые кейсы без уведомления
    и разослать их через notify_all. Помечает отправленное в app_settings."""
    from app import notify

    db = SessionLocal()
    sent: list[dict] = []
    try:
        from app.models import Alert, Case

        min_risk = float(settings.notify_min_risk)
        now = datetime.utcnow()
        cutoff = now - timedelta(hours=int(settings.notify_lookback_hours))

        # 1. Непрочитанные критические алерты (только свежие — окно cutoff
        #    защищает от лавины исторических алертов при первой настройке канала).
        alerts = (
            db.query(Alert)
            .filter(Alert.is_read.is_(False))
            .filter(Alert.severity == "critical")
            .filter(Alert.created_at >= cutoff)
            .order_by(Alert.created_at.desc())
            .limit(50)
            .all()
        )
        for a in alerts:
            key = f"alert:{a.id}"
            if _is_notified(db, key):
                continue
            subject = "Критический алерт AI Media Watch"
            text = (
                f"{a.title or 'Алерт'}\n\n{a.detail or ''}\n\n"
                f"Уровень: {a.severity}. Дело: {a.case_id or '—'}."
            )
            results = notify.notify_all(
                subject,
                text,
                meta={"type": "alert", "alert_id": a.id, "case_id": a.case_id},
            )
            _mark_notified(db, key)
            sent.append({"alert_id": a.id, "results": results})

        # 2. Высокорисковые кейсы (риск >= notify_min_risk, только свежие).
        cases = (
            db.query(Case)
            .filter(Case.risk_score >= min_risk)
            .filter(Case.created_at >= cutoff)
            .order_by(Case.created_at.desc())
            .limit(50)
            .all()
        )
        for c in cases:
            key = f"case:{c.id}"
            if _is_notified(db, key):
                continue
            title = c.video.title if c.video else c.id
            subject = "Высокорисковое дело AI Media Watch"
            text = (
                f"{title}\n\nКатегория: {c.category}. "
                f"Риск: {round(c.risk_score or 0, 1)}. "
                f"Приоритет: {c.priority}.\n\n{c.summary or ''}"
            )
            results = notify.notify_all(
                subject,
                text,
                meta={
                    "type": "case",
                    "case_id": c.id,
                    "risk": c.risk_score,
                    "category": c.category,
                },
            )
            _mark_notified(db, key)
            sent.append({"case_id": c.id, "results": results})

        db.commit()
        return {"notified": len(sent), "items": sent}
    except Exception as exc:  # noqa: BLE001
        logger.warning("scan_and_notify failed: %s", exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return {"notified": len(sent), "items": sent, "error": str(exc)[:200]}
    finally:
        db.close()

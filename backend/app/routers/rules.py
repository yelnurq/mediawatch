"""Движок правил оповещений, веса риск-движка и аудит (additive).

Все ответы graceful (HTTP 200 с JSON), тяжёлые/опциональные зависимости —
лениво и под try/except. Пользовательские строки на русском языке.

Эндпоинты:
  * CRUD правил:           GET/POST /rules, POST /rules/{id}/toggle, DELETE /rules/{id}
  * Применение правил:     POST /rules/evaluate?case_id=
  * Веса риск-движка:      GET/POST /system/risk-weights
  * Аудит:                 GET /audit
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ActivityEvent, Alert, Case
from app.models_rules import AlertRule
from app.security.auth import require_role

logger = logging.getLogger("amw.rules")

router = APIRouter(tags=["rules"])


# ---------------------------------------------------------------------------
# Сериализация
# ---------------------------------------------------------------------------
def _rule_dict(r: AlertRule) -> dict:
    return {
        "id": r.id,
        "name": r.name,
        "category": r.category,
        "min_risk": r.min_risk,
        "indicator": r.indicator,
        "action": r.action,
        "severity": r.severity,
        "enabled": r.enabled,
        "hits": r.hits,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


# ---------------------------------------------------------------------------
# CRUD правил
# ---------------------------------------------------------------------------
class RuleBody(BaseModel):
    name: str
    category: str | None = None
    min_risk: float = 0.0
    indicator: str | None = None
    action: str = "alert"  # alert / escalate / notify
    severity: str = "high"


@router.get("/rules")
def list_rules(db: Session = Depends(get_db)):
    rows = db.query(AlertRule).order_by(AlertRule.created_at.desc()).all()
    return {"items": [_rule_dict(r) for r in rows]}


@router.post("/rules")
def create_rule(
    body: RuleBody,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
):
    name = (body.name or "").strip()
    if not name:
        return {"ok": False, "detail": "Не указано название правила"}
    action = body.action if body.action in ("alert", "escalate", "notify") else "alert"
    try:
        rule = AlertRule(
            name=name,
            category=(body.category or None),
            min_risk=float(body.min_risk or 0.0),
            indicator=(body.indicator or None),
            action=action,
            severity=body.severity or "high",
        )
        db.add(rule)
        db.commit()
        db.refresh(rule)
        return {"ok": True, "rule": _rule_dict(rule)}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("create_rule failed: %s", exc)
        return {"ok": False, "detail": f"Ошибка создания правила: {str(exc)[:200]}"}


@router.post("/rules/{rule_id}/toggle")
def toggle_rule(
    rule_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
):
    rule = db.get(AlertRule, rule_id)
    if rule is None:
        raise HTTPException(404, "Правило не найдено")
    rule.enabled = not rule.enabled
    db.commit()
    return {"id": rule.id, "enabled": rule.enabled}


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
):
    rule = db.get(AlertRule, rule_id)
    if rule is None:
        raise HTTPException(404, "Правило не найдено")
    db.delete(rule)
    db.commit()
    return {"deleted": rule_id}


# ---------------------------------------------------------------------------
# Применение правил к кейсу
# ---------------------------------------------------------------------------
def _case_indicators(case: Case) -> list[str]:
    raw = case.indicators or []
    out: list[str] = []
    for item in raw:
        if isinstance(item, str):
            out.append(item.lower())
        elif isinstance(item, dict):
            for key in ("value", "label", "type", "name"):
                v = item.get(key)
                if isinstance(v, str):
                    out.append(v.lower())
    return out


@router.post("/rules/evaluate")
def evaluate_rules(case_id: str, db: Session = Depends(get_db)):
    """Применить все активные правила к указанному кейсу.

    Правило срабатывает, если совпадает категория (или категория не задана),
    risk_score >= min_risk и индикатор пуст или присутствует среди индикаторов
    кейса. Для сработавшего правила выполняется его действие.
    """
    case = db.get(Case, case_id)
    if case is None:
        return {"ok": False, "detail": "Кейс не найден", "matched": []}

    indicators = _case_indicators(case)
    rules = db.query(AlertRule).filter(AlertRule.enabled.is_(True)).all()
    matched: list[dict] = []

    for rule in rules:
        # Категория
        if rule.category and (case.category or "").lower() != rule.category.lower():
            continue
        # Порог риска
        if (case.risk_score or 0.0) < (rule.min_risk or 0.0):
            continue
        # Индикатор
        if rule.indicator:
            needle = rule.indicator.lower()
            if not any(needle in ind for ind in indicators):
                continue

        # Правило сработало — выполнить действие
        result = {"action": rule.action, "ok": True, "detail": ""}
        try:
            if rule.action == "alert":
                alert = Alert(
                    case_id=case.id,
                    title=f"Правило: {rule.name}",
                    detail=(
                        f"Сработало правило «{rule.name}» для кейса {case.id} "
                        f"(риск {case.risk_score}, категория {case.category})."
                    ),
                    severity=rule.severity or "high",
                )
                db.add(alert)
                result["detail"] = "Создано оповещение"
            elif rule.action == "escalate":
                case.analyst_verdict = "escalated"
                case.status = "escalated"
                result["detail"] = "Кейс эскалирован"
            elif rule.action == "notify":
                try:
                    from app.notify import notify_all

                    channels = notify_all(
                        subject=f"AI Media Watch — правило «{rule.name}»",
                        text=(
                            f"Кейс {case.id} соответствует правилу «{rule.name}». "
                            f"Риск {case.risk_score}, категория {case.category}."
                        ),
                        meta={"case_id": case.id, "rule_id": rule.id},
                    )
                    result["channels"] = channels
                    result["detail"] = "Уведомления разосланы"
                except Exception as exc:  # noqa: BLE001
                    logger.warning("notify_all failed: %s", exc)
                    result["ok"] = False
                    result["detail"] = f"Ошибка уведомления: {str(exc)[:160]}"
            else:
                result["ok"] = False
                result["detail"] = "Неизвестное действие"

            rule.hits = (rule.hits or 0) + 1
            # Журнал активности
            db.add(
                ActivityEvent(
                    kind="system",
                    actor="rules-engine",
                    case_id=case.id,
                    message=f"Сработало правило «{rule.name}» -> {rule.action}",
                    meta={"rule_id": rule.id, "action": rule.action},
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("rule action failed: %s", exc)
            result["ok"] = False
            result["detail"] = f"Ошибка действия: {str(exc)[:160]}"

        entry = _rule_dict(rule)
        entry["result"] = result
        matched.append(entry)

    try:
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("evaluate_rules commit failed: %s", exc)
        return {"ok": False, "detail": f"Ошибка применения правил: {str(exc)[:200]}", "matched": []}

    return {"ok": True, "case_id": case.id, "matched": matched, "count": len(matched)}


# ---------------------------------------------------------------------------
# Веса риск-движка
# ---------------------------------------------------------------------------
@router.get("/system/risk-weights")
def get_risk_weights():
    from app import risk_engine

    return {"weights": risk_engine.active_weights(), "defaults": risk_engine.WEIGHTS}


class RiskWeightsBody(BaseModel):
    weights: dict


@router.post("/system/risk-weights")
def set_risk_weights(
    body: RiskWeightsBody,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
):
    from app import risk_engine

    try:
        applied = risk_engine.set_runtime_weights(body.weights or {})
    except Exception as exc:  # noqa: BLE001
        logger.warning("set_runtime_weights failed: %s", exc)
        return {"ok": False, "detail": f"Ошибка применения весов: {str(exc)[:200]}"}

    # Сохранить в AppSetting для восстановления после перезапуска
    try:
        from app.settings_store import set_setting

        set_setting(db, "risk_weights", json.dumps(applied))
    except Exception as exc:  # noqa: BLE001
        logger.warning("persist risk_weights failed: %s", exc)

    return {"ok": True, "weights": applied}


# ---------------------------------------------------------------------------
# Аудит
# ---------------------------------------------------------------------------
@router.get("/audit")
def audit(
    limit: int = 50,
    kind: str | None = None,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
):
    """Объединённый журнал аудита: AuditLog (security) + ActivityEvent.

    Если модуль/таблица security недоступны — возвращаются только события
    активности. Результат отсортирован по времени (новые сверху).
    """
    try:
        limit = max(1, min(int(limit), 500))
    except (TypeError, ValueError):
        limit = 50

    items: list[dict] = []

    # 1) Журнал безопасности (audit_logs) — может отсутствовать
    try:
        from app.security.models import AuditLog

        q = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
        for row in q.all():
            items.append(
                {
                    "source": "audit",
                    "actor": row.actor,
                    "action": row.action,
                    "resource": row.resource,
                    "ip": row.ip,
                    "detail": row.detail,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
            )
    except Exception as exc:  # noqa: BLE001
        logger.info("audit_logs unavailable: %s", exc)

    # 2) События активности (review / case / system) как аудит
    try:
        allowed = ("review", "case", "system")
        eq = db.query(ActivityEvent).filter(ActivityEvent.kind.in_(allowed))
        if kind:
            eq = eq.filter(ActivityEvent.kind == kind)
        eq = eq.order_by(ActivityEvent.created_at.desc()).limit(limit)
        for ev in eq.all():
            items.append(
                {
                    "source": "activity",
                    "actor": ev.actor,
                    "action": ev.kind,
                    "resource": ev.case_id or "",
                    "ip": "",
                    "detail": {"message": ev.message, **(ev.meta or {})},
                    "created_at": ev.created_at.isoformat() if ev.created_at else None,
                }
            )
    except Exception as exc:  # noqa: BLE001
        logger.info("activity_events unavailable: %s", exc)

    # Если запрошен конкретный kind, отфильтровать и объединённый список тоже
    if kind:
        items = [it for it in items if it.get("action") == kind]

    # Сортировка по времени (новые сверху), None в конец
    items.sort(key=lambda it: it.get("created_at") or "", reverse=True)

    return {"items": items[:limit]}

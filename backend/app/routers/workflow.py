"""Рабочий процесс расследования — связный сквозной сценарий аналитика.

Состояние выводится из существующих данных кейса (без новых таблиц): стадия,
прогресс, живой чек-лист и приоритетные действия. Действия реально меняют
состояние (вердикт, статус, списки наблюдения, мониторы) и пишутся в активность.
"""
from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.auth import require_role
from app.models import (
    Account,
    ActivityEvent,
    Alert,
    Campaign,
    Case,
    CaseEntity,
    Entity,
    Video,
    Watchlist,
)

logger = logging.getLogger("amw.workflow")
router = APIRouter(tags=["workflow"])

GAMBLING_INVEST = {"Illegal Gambling", "Investment Fraud", "Pyramid Scheme", "Crypto Scam"}
ENTITY_RU = {"telegram": "Telegram", "website": "сайт", "wallet": "кошелёк",
             "phone": "телефон", "email": "email"}


def _ctx(db: Session, case_id: str):
    case = db.get(Case, case_id)
    if case is None:
        return None, None, None, None
    video = db.get(Video, case.video_id)
    account = db.get(Account, video.account_id) if video else None
    ents = (
        db.query(Entity).join(CaseEntity, CaseEntity.entity_id == Entity.id)
        .filter(CaseEntity.case_id == case_id).all()
    )
    return case, video, account, ents


def _stage(case: Case) -> str:
    if case.status == "closed":
        return "Закрыт"
    if case.analyst_verdict in ("confirmed", "escalated"):
        return "Решение / действие"
    if case.analyst_verdict == "dismissed":
        return "Закрыт"
    if case.status == "in_review":
        return "Расследование"
    return "Триаж"


def _build_workflow(db: Session, case: Case, ents: list[Entity]) -> dict:
    ent_values = [e.value for e in ents]
    # покрытие списков наблюдения
    wl_terms = {w.term.lower() for w in db.query(Watchlist).all()}
    watchlisted = any(
        (e.value.lower() in wl_terms) or any(t in e.value.lower() for t in wl_terms)
        for e in ents
    ) if ents else False
    reviewed = case.analyst_verdict != "unreviewed"
    actioned = case.status in ("escalated", "closed") or case.analyst_verdict == "escalated"

    checklist = [
        {"key": "evidence", "title": "Доказательства собраны",
         "done": bool((case.indicators or []) or (case.summary or "")),
         "hint": "Транскрипт, индикаторы и риск-разбор присутствуют."},
        {"key": "entities", "title": "Сущности извлечены",
         "done": bool(ents),
         "hint": f"Извлечено сущностей: {len(ents)}." if ents else "Сущности не обнаружены.",
         "link": f"/cases/{case.id}#entities"},
        {"key": "watchlist", "title": "Сущности на контроле",
         "done": watchlisted or not ents,
         "hint": "Добавьте контактные/финансовые сущности в списки наблюдения.",
         "action": "watchlist_entities" if ents and not watchlisted else None},
        {"key": "duplicates", "title": "Проверка перезаливов",
         "done": False, "optional": True,
         "hint": "Поиск дубликатов ролика по сети аккаунтов.",
         "link": f"/cases/{case.id}#duplicates"},
        {"key": "network", "title": "Атрибуция сети / оператора",
         "done": bool(case_campaign(db, case)),
         "hint": "Кейс привязан к мошеннической сети." if case_campaign(db, case)
                 else "Проверьте авто-связанные сети и оператора.",
         "link": "/operators"},
        {"key": "license", "title": "Проверка лицензии",
         "done": case.category not in GAMBLING_INVEST,
         "optional": case.category not in GAMBLING_INVEST,
         "hint": "Сверьте бренд с реестром лицензированных операторов.",
         "link": f"/cases/{case.id}#license"},
        {"key": "verdict", "title": "Вердикт аналитика",
         "done": reviewed,
         "hint": "Подтвердите, эскалируйте или отклоните кейс.",
         "action": "verdict" if not reviewed else None},
        {"key": "action", "title": "Меры реагирования",
         "done": actioned,
         "hint": "Сформируйте отчёт и жалобу площадке/регулятору.",
         "action": "report" if reviewed and not actioned else None},
        {"key": "resolved", "title": "Кейс закрыт",
         "done": case.status == "closed",
         "hint": "Завершите расследование после принятия мер.",
         "action": "resolve" if case.status != "closed" else None},
    ]

    core = [c for c in checklist if not c.get("optional")]
    done = sum(1 for c in core if c["done"])
    progress = round(done / len(core) * 100) if core else 0

    # приоритетные следующие действия
    next_actions = []
    if not reviewed:
        next_actions.append({"label": "Подтвердить угрозу", "action": "confirm", "kind": "primary"})
        next_actions.append({"label": "Эскалировать", "action": "escalate", "kind": "warning"})
        next_actions.append({"label": "Отклонить", "action": "dismiss", "kind": "ghost"})
    else:
        if ents and not watchlisted:
            next_actions.append({"label": "Сущности в наблюдение", "action": "watchlist_entities", "kind": "secondary"})
            next_actions.append({"label": "Отслеживать сущности", "action": "monitor_entities", "kind": "secondary"})
        next_actions.append({"label": "Сформировать отчёт (PDF)", "action": "report", "kind": "secondary"})
        next_actions.append({"label": "Жалоба площадке", "action": "complaint_platform", "kind": "secondary"})
        if case.category in GAMBLING_INVEST:
            next_actions.append({"label": "Жалоба регулятору", "action": "complaint_regulator", "kind": "secondary"})
        if case.status != "closed":
            next_actions.append({"label": "Закрыть кейс", "action": "resolve", "kind": "ghost"})

    return {
        "case_id": case.id,
        "stage": _stage(case),
        "stages": ["Триаж", "Расследование", "Решение / действие", "Закрыт"],
        "progress": progress,
        "verdict": case.analyst_verdict,
        "status": case.status,
        "risk_score": case.risk_score,
        "checklist": checklist,
        "next_actions": next_actions[:5],
    }


def case_campaign(db: Session, case: Case) -> Campaign | None:
    v = db.get(Video, case.video_id)
    if v and v.campaign_id:
        return db.get(Campaign, v.campaign_id)
    return None


@router.get("/cases/{case_id}/workflow")
def get_workflow(case_id: str, db: Session = Depends(get_db)):
    case, _v, _a, ents = _ctx(db, case_id)
    if case is None:
        raise HTTPException(404, "Кейс не найден")
    return _build_workflow(db, case, ents)


class ActionBody(BaseModel):
    action: str
    actor: str | None = "Lead Analyst"


@router.post("/cases/{case_id}/action")
def do_action(case_id: str, body: ActionBody, db: Session = Depends(get_db),
              user: dict = Depends(require_role("analyst"))):
    case, video, account, ents = _ctx(db, case_id)
    if case is None:
        raise HTTPException(404, "Кейс не найден")
    a = body.action
    actor = body.actor or "Lead Analyst"
    msg = ""
    extra: dict = {}

    if a in ("confirm", "escalate", "dismiss"):
        verdict = {"confirm": "confirmed", "escalate": "escalated", "dismiss": "dismissed"}[a]
        prev = case.analyst_verdict
        case.analyst_verdict = verdict
        case.reviewed_at = datetime.utcnow()
        case.status = {"confirmed": "open", "escalated": "escalated", "dismissed": "closed"}[verdict]
        case.assignee = case.assignee or actor
        msg = f"Вердикт: {prev} → {verdict}"
        db.add(ActivityEvent(kind="review", actor=actor, case_id=case_id,
                             message=msg, meta={"verdict": verdict}))

    elif a == "watchlist_entities":
        created = 0
        for e in ents:
            term = e.value
            slug = "wl_" + "".join(ch if ch.isalnum() else "_" for ch in term.lower())[:28]
            if not db.get(Watchlist, slug) and not db.query(Watchlist).filter(Watchlist.term == term).first():
                db.add(Watchlist(id=slug, term=term, type=e.type if e.type in
                       ("telegram", "wallet", "domain", "email") else "keyword",
                       severity="high", note=f"Из кейса {case_id}"))
                created += 1
        msg = f"Добавлено в списки наблюдения: {created} сущностей"
        extra["created"] = created
        db.add(ActivityEvent(kind="case", actor=actor, case_id=case_id, message=msg))

    elif a == "monitor_entities":
        added = 0
        try:
            from app.models_ops import EntityMonitor
            EntityMonitor.__table__.create(bind=db.get_bind(), checkfirst=True)
            for e in ents:
                exists = db.query(EntityMonitor).filter(EntityMonitor.entity_id == e.id,
                                                        EntityMonitor.active.is_(True)).first()
                if not exists:
                    db.add(EntityMonitor(entity_id=e.id, baseline_cases=0, baseline_risk=e.risk,
                                         active=True, created_at=datetime.utcnow()))
                    added += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("monitor_entities failed: %s", exc)
        msg = f"Поставлено на мониторинг: {added} сущностей"
        extra["added"] = added
        db.add(ActivityEvent(kind="case", actor=actor, case_id=case_id, message=msg))

    elif a == "report":
        extra["url"] = f"/api/reports/{case_id}.pdf"
        msg = "Сформирован PDF-отчёт"
        db.add(ActivityEvent(kind="case", actor=actor, case_id=case_id, message=msg))

    elif a in ("complaint_platform", "complaint_regulator"):
        target = "platform" if a == "complaint_platform" else "regulator"
        extra["complaint_endpoint"] = f"/api/cases/{case_id}/complaint"
        extra["target"] = target
        msg = f"Подготовка жалобы: {target}"
        db.add(ActivityEvent(kind="case", actor=actor, case_id=case_id, message=msg))

    elif a == "resolve":
        case.status = "closed"
        msg = "Кейс закрыт"
        db.add(ActivityEvent(kind="review", actor=actor, case_id=case_id, message=msg))

    else:
        raise HTTPException(400, f"Неизвестное действие: {a}")

    db.commit()
    return {"status": "ok", "message": msg, **extra,
            "workflow": _build_workflow(db, case, ents)}

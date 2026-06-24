"""Intel-ops: авто-кластеры, экспорт IOC (CSV/JSON/STIX), импорт списков
наблюдения и мониторы сущностей.

Только additive: новый роутер, self-prefixed пути. Все тяжёлые/опциональные
зависимости (networkx) импортируются лениво. Любые ошибки -> graceful JSON
с HTTP 200. Весь текст для аналитика — на русском.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
from collections import Counter
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.auth import require_role
from app.models import (
    Account,
    ActivityEvent,
    Case,
    CaseEntity,
    Entity,
    Video,
    Watchlist,
)

logger = logging.getLogger("amw.intel_ops")
router = APIRouter(tags=["intel-ops"])


# ---------------------------------------------------------------------------
# Вспомогательное
# ---------------------------------------------------------------------------
def _ensure_tables() -> None:
    """Гарантирует создание новых таблиц (idempotent, без правки моделей)."""
    try:
        from app.database import engine
        from app.models_ops import DiscoveryCandidate, EntityMonitor  # noqa: F401

        EntityMonitor.__table__.create(bind=engine, checkfirst=True)
        DiscoveryCandidate.__table__.create(bind=engine, checkfirst=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("create intel-ops tables failed: %s", exc)


def _entity_case_ids(db: Session, entity_id: str) -> list[str]:
    rows = db.query(CaseEntity.case_id).filter(CaseEntity.entity_id == entity_id).all()
    return sorted({r[0] for r in rows})


def _entity_metrics(db: Session, entity_id: str) -> tuple[int, float]:
    """Возвращает (число связанных кейсов, средний риск этих кейсов)."""
    case_ids = _entity_case_ids(db, entity_id)
    if not case_ids:
        return 0, 0.0
    scores = [
        c.risk_score
        for c in db.query(Case.risk_score).filter(Case.id.in_(case_ids)).all()
    ]
    avg = round(sum(scores) / len(scores), 1) if scores else 0.0
    return len(case_ids), avg


# ---------------------------------------------------------------------------
# GET /networks/auto — автоматические кластеры кейсов
# ---------------------------------------------------------------------------
@router.get("/networks/auto")
def auto_networks(db: Session = Depends(get_db)):
    """Строит граф: узлы — кейсы, ребро если кейсы делят общую сущность или
    аккаунт. Возвращает связные компоненты (>=2 кейсов) как кластеры."""
    try:
        import networkx as nx  # ленивый импорт
    except Exception as exc:  # noqa: BLE001
        logger.warning("networkx unavailable: %s", exc)
        return {"clusters": [], "count": 0, "note": "Библиотека графов недоступна"}

    try:
        cases = db.query(Case.id, Case.risk_score, Case.video_id, Case.category).all()
        if not cases:
            return {"clusters": [], "count": 0}

        case_risk = {c.id: c.risk_score for c in cases}
        case_category = {c.id: c.category for c in cases}
        case_account: dict[str, str | None] = {}

        # Кейс -> аккаунт (через видео)
        vid_account = {
            v.id: v.account_id
            for v in db.query(Video.id, Video.account_id).all()
        }
        for c in cases:
            case_account[c.id] = vid_account.get(c.video_id)

        # Кейс -> сущности
        case_entities: dict[str, set[str]] = {}
        for ce in db.query(CaseEntity.case_id, CaseEntity.entity_id).all():
            case_entities.setdefault(ce.case_id, set()).add(ce.entity_id)

        # Обратные индексы для построения рёбер
        entity_to_cases: dict[str, set[str]] = {}
        for cid, ents in case_entities.items():
            for e in ents:
                entity_to_cases.setdefault(e, set()).add(cid)
        account_to_cases: dict[str, set[str]] = {}
        for cid, acc in case_account.items():
            if acc:
                account_to_cases.setdefault(acc, set()).add(cid)

        graph = nx.Graph()
        for c in cases:
            graph.add_node(c.id)
        for group in list(entity_to_cases.values()) + list(account_to_cases.values()):
            grp = sorted(group)
            for i in range(len(grp)):
                for j in range(i + 1, len(grp)):
                    graph.add_edge(grp[i], grp[j])

        ent_value = {
            e.id: e.value for e in db.query(Entity.id, Entity.value).all()
        }
        acc_name = {
            a.id: (a.username or a.id)
            for a in db.query(Account.id, Account.username).all()
        }

        clusters = []
        idx = 0
        for comp in nx.connected_components(graph):
            comp_cases = sorted(comp)
            if len(comp_cases) < 2:
                continue
            idx += 1
            comp_set = set(comp_cases)

            shared_entities = sorted(
                {
                    ent_value.get(e, e)
                    for e, cs in entity_to_cases.items()
                    if len(cs & comp_set) >= 2
                }
            )
            shared_accounts = sorted(
                {
                    acc_name.get(a, a)
                    for a, cs in account_to_cases.items()
                    if len(cs & comp_set) >= 2
                }
            )
            risks = [case_risk.get(c, 0.0) for c in comp_cases]
            risk_avg = round(sum(risks) / len(risks), 1) if risks else 0.0

            # §10/§12 — предполагаемые организаторы / центральные узлы сети:
            # ранжируем аккаунты кластера по числу подконтрольных кейсов и охвату
            # общих реквизитов (сущностей). Это центр управления распространением.
            acc_in_cluster: dict[str, set[str]] = {}
            for a, cs in account_to_cases.items():
                inter = cs & comp_set
                if inter:
                    acc_in_cluster[a] = inter
            organizers = []
            for a, acases in acc_in_cluster.items():
                reach: set[str] = set()
                for cid in acases:
                    reach |= case_entities.get(cid, set())
                organizers.append(
                    {
                        "account": acc_name.get(a, a),
                        "account_id": a,
                        "cases": len(acases),
                        "entity_reach": len(reach),
                        "score": len(acases) * 2 + len(reach),
                    }
                )
            organizers.sort(key=lambda x: x["score"], reverse=True)
            for i, o in enumerate(organizers):
                o["role"] = (
                    "Организатор" if i == 0 and o["score"] >= 4
                    else "Ключевой участник" if o["score"] >= 3
                    else "Участник"
                )
            organizers = organizers[:3]

            # §10 — тип сети по доминирующей категории кейсов кластера.
            cat_counter = Counter(
                case_category.get(c) for c in comp_cases if case_category.get(c)
            )
            dominant_category = cat_counter.most_common(1)[0][0] if cat_counter else None

            clusters.append(
                {
                    "id": f"cluster_{idx}",
                    "size": len(comp_cases),
                    "cases": comp_cases,
                    "shared_entities": shared_entities,
                    "shared_accounts": shared_accounts,
                    "risk_avg": risk_avg,
                    "organizers": organizers,
                    "category": dominant_category,
                }
            )

        clusters.sort(key=lambda c: (c["size"], c["risk_avg"]), reverse=True)
        return {"clusters": clusters, "count": len(clusters)}
    except Exception as exc:  # noqa: BLE001
        logger.exception("auto_networks failed")
        return {"clusters": [], "count": 0, "error": str(exc)}


# ---------------------------------------------------------------------------
# IOC-экспорт
# ---------------------------------------------------------------------------
def _ioc_rows(db: Session) -> list[dict]:
    rows: list[dict] = []
    try:
        entities = db.query(Entity).all()
        # entity -> связанные кейсы
        links: dict[str, list[str]] = {}
        for ce in db.query(CaseEntity.entity_id, CaseEntity.case_id).all():
            links.setdefault(ce.entity_id, []).append(ce.case_id)
        for e in entities:
            linked = sorted(set(links.get(e.id, [])))
            rows.append(
                {
                    "id": e.id,
                    "type": e.type,
                    "value": e.value,
                    "risk": round(e.risk or 0.0, 1),
                    "linked_cases": linked,
                    "first_seen": e.first_seen.isoformat() if e.first_seen else "",
                    "last_seen": e.last_seen.isoformat() if e.last_seen else "",
                }
            )
    except Exception:  # noqa: BLE001
        logger.exception("_ioc_rows failed")
    return rows


@router.get("/export/iocs.csv")
def export_iocs_csv(db: Session = Depends(get_db)):
    rows = _ioc_rows(db)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["type", "value", "risk", "linked_cases", "first_seen", "last_seen"]
    )
    for r in rows:
        writer.writerow(
            [
                r["type"],
                r["value"],
                r["risk"],
                ";".join(r["linked_cases"]),
                r["first_seen"],
                r["last_seen"],
            ]
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=iocs.csv"},
    )


@router.get("/export/iocs.json")
def export_iocs_json(db: Session = Depends(get_db)):
    rows = _ioc_rows(db)
    payload = json.dumps(
        {"generated_at": datetime.utcnow().isoformat(), "count": len(rows), "iocs": rows},
        ensure_ascii=False,
        indent=2,
    )
    return StreamingResponse(
        iter([payload]),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=iocs.json"},
    )


def _stix_pattern(etype: str, value: str) -> str | None:
    """Упрощённый STIX 2.1 pattern по типу сущности."""
    t = (etype or "").lower()
    v = (value or "").replace("'", "")
    if not v:
        return None
    if t in ("wallet", "crypto", "btc", "eth"):
        return f"[financial-account:account_number = '{v}']"
    if t in ("domain", "website", "url", "site"):
        return f"[domain-name:value = '{v}']"
    if t == "email":
        return f"[email-addr:value = '{v}']"
    if t == "phone":
        return f"[phone-number:value = '{v}']"  # ориентир, расширение STIX
    if t == "telegram":
        return f"[user-account:account_login = '{v}']"
    # дефолт — произвольный артефакт по содержимому
    return f"[artifact:payload_bin = '{v}']"


@router.get("/export/iocs.stix")
def export_iocs_stix(db: Session = Depends(get_db)):
    rows = _ioc_rows(db)
    objects = []
    for r in rows:
        pattern = _stix_pattern(r["type"], r["value"])
        if not pattern:
            continue
        first = r["first_seen"] or datetime.utcnow().isoformat()
        stix_id = "indicator--" + re.sub(r"[^a-f0-9]", "0", (r["id"] or "x").lower())[:32].ljust(32, "0")
        # формат UUID-подобный для читаемости
        stix_id = (
            "indicator--"
            + stix_id.split("--")[1][:8]
            + "-"
            + stix_id.split("--")[1][8:12]
            + "-"
            + stix_id.split("--")[1][12:16]
            + "-"
            + stix_id.split("--")[1][16:20]
            + "-"
            + stix_id.split("--")[1][20:32]
        )
        objects.append(
            {
                "type": "indicator",
                "spec_version": "2.1",
                "id": stix_id,
                "created": first,
                "modified": r["last_seen"] or first,
                "name": f"{r['type']}: {r['value']}",
                "description": (
                    f"Связанные кейсы: {', '.join(r['linked_cases']) or 'нет'}. "
                    f"Уровень риска: {r['risk']}."
                ),
                "indicator_types": ["malicious-activity"],
                "pattern": pattern,
                "pattern_type": "stix",
                "valid_from": first,
                "confidence": int(max(0, min(100, r["risk"]))),
            }
        )

    bundle = {
        "type": "bundle",
        "id": "bundle--ai-media-watch-iocs",
        "objects": objects,
    }
    payload = json.dumps(bundle, ensure_ascii=False, indent=2)
    return StreamingResponse(
        iter([payload]),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=iocs.stix.json"},
    )


# ---------------------------------------------------------------------------
# POST /watchlists/import — импорт CSV (term,type,severity или просто строки)
# ---------------------------------------------------------------------------
def _slug(term: str) -> str:
    return "wl_" + re.sub(r"[^a-z0-9]+", "_", term.lower())[:24]


@router.post("/watchlists/import")
async def import_watchlists(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    try:
        raw = await file.read()
        text = raw.decode("utf-8-sig", errors="replace")
    except Exception as exc:  # noqa: BLE001
        return {"created": 0, "error": f"Не удалось прочитать файл: {exc}"}

    created = 0
    skipped = 0
    try:
        reader = csv.reader(io.StringIO(text))
        for row in reader:
            if not row:
                continue
            cells = [c.strip() for c in row]
            term = cells[0] if cells else ""
            if not term:
                continue
            # пропуск возможной строки-заголовка
            if term.lower() in ("term", "термин", "keyword", "слово"):
                continue
            wtype = cells[1] if len(cells) > 1 and cells[1] else "keyword"
            severity = cells[2] if len(cells) > 2 and cells[2] else "high"

            slug = _slug(term)
            base, i = slug, 1
            while db.get(Watchlist, slug):
                # уже есть точно такой термин — не дублируем
                existing = db.get(Watchlist, slug)
                if existing and existing.term.lower() == term.lower():
                    slug = None
                    break
                slug = f"{base}_{i}"
                i += 1
            if slug is None:
                skipped += 1
                continue

            db.add(
                Watchlist(
                    id=slug,
                    term=term,
                    type=wtype,
                    severity=severity,
                    note="Импорт из файла",
                )
            )
            created += 1

        if created:
            db.add(
                ActivityEvent(
                    kind="system",
                    actor="intel-ops",
                    case_id=None,
                    message=f"Импортировано терминов в список наблюдения: {created}",
                    meta={"created": created, "skipped": skipped},
                )
            )
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("import_watchlists failed")
        return {"created": created, "skipped": skipped, "error": str(exc)}

    return {"created": created, "skipped": skipped}


# ---------------------------------------------------------------------------
# Мониторы сущностей
# ---------------------------------------------------------------------------
class MonitorBody(BaseModel):
    entity_id: str


@router.post("/monitors")
def create_monitor(
    body: MonitorBody,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    _ensure_tables()
    try:
        from app.models_ops import EntityMonitor

        entity = db.get(Entity, body.entity_id)
        if entity is None:
            return {"status": "not_found", "error": "Сущность не найдена"}

        cases, risk = _entity_metrics(db, body.entity_id)
        mon = EntityMonitor(
            entity_id=body.entity_id,
            baseline_cases=cases,
            baseline_risk=risk,
            active=True,
            last_checked=datetime.utcnow(),
        )
        db.add(mon)
        db.add(
            ActivityEvent(
                kind="system",
                actor="intel-ops",
                case_id=None,
                message=f"Поставлена на мониторинг сущность {entity.type}: {entity.value}",
                meta={"entity_id": body.entity_id, "baseline_cases": cases},
            )
        )
        db.commit()
        return {
            "status": "created",
            "id": mon.id,
            "entity_id": body.entity_id,
            "baseline_cases": cases,
            "baseline_risk": risk,
        }
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("create_monitor failed")
        return {"status": "error", "error": str(exc)}


@router.get("/monitors")
def list_monitors(db: Session = Depends(get_db)):
    _ensure_tables()
    try:
        from app.models_ops import EntityMonitor

        mons = (
            db.query(EntityMonitor)
            .filter(EntityMonitor.active == True)  # noqa: E712
            .order_by(EntityMonitor.created_at.desc())
            .all()
        )
        ent_map = {e.id: e for e in db.query(Entity).all()}

        items = []
        for m in mons:
            cur_cases, cur_risk = _entity_metrics(db, m.entity_id)
            delta = cur_cases - (m.baseline_cases or 0)
            ent = ent_map.get(m.entity_id)
            # обновляем отметку проверки
            m.last_checked = datetime.utcnow()
            items.append(
                {
                    "id": m.id,
                    "entity_id": m.entity_id,
                    "entity_type": ent.type if ent else "",
                    "entity_value": ent.value if ent else m.entity_id,
                    "baseline_cases": m.baseline_cases,
                    "baseline_risk": m.baseline_risk,
                    "current_cases": cur_cases,
                    "current_risk": cur_risk,
                    "delta_cases": delta,
                    "changed": delta > 0,
                    "created_at": m.created_at.isoformat() if m.created_at else "",
                    "last_checked": m.last_checked.isoformat(),
                }
            )
        db.commit()
        items.sort(key=lambda x: (x["changed"], x["delta_cases"]), reverse=True)
        return {"items": items, "count": len(items)}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("list_monitors failed")
        return {"items": [], "count": 0, "error": str(exc)}


@router.delete("/monitors/{monitor_id}")
def delete_monitor(
    monitor_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    _ensure_tables()
    try:
        from app.models_ops import EntityMonitor

        mon = db.get(EntityMonitor, monitor_id)
        if mon is None:
            return {"status": "not_found", "deleted": None}
        db.delete(mon)
        db.commit()
        return {"status": "deleted", "deleted": monitor_id}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("delete_monitor failed")
        return {"status": "error", "error": str(exc)}


# ---------------------------------------------------------------------------
# Фронтир обнаружения: триаж кандидатов (каналы/пользователи из упоминаний)
# ---------------------------------------------------------------------------
@router.get("/candidates")
def list_candidates(status: str = "pending", db: Session = Depends(get_db)):
    """Очередь обнаруженных каналов/пользователей на триаж, по убыванию числа
    упоминаний (часто упоминаемые = выше приоритет)."""
    _ensure_tables()
    try:
        from app.models_ops import DiscoveryCandidate

        q = db.query(DiscoveryCandidate)
        if status and status != "all":
            q = q.filter(DiscoveryCandidate.status == status)
        rows = (
            q.order_by(
                DiscoveryCandidate.mention_count.desc(), DiscoveryCandidate.first_seen.desc()
            )
            .limit(300)
            .all()
        )
        items = [
            {
                "id": c.id,
                "entity_type": c.entity_type,
                "entity_value": c.entity_value,
                "source_channel": c.source_channel,
                "status": c.status,
                "mention_count": c.mention_count,
                "collected_by": c.collected_by,
                "collected_at": c.collected_at.isoformat() if c.collected_at else None,
                "first_seen": c.first_seen.isoformat() if c.first_seen else "",
            }
            for c in rows
        ]
        counts: dict[str, int] = {}
        for (st,) in db.query(DiscoveryCandidate.status).all():
            counts[st] = counts.get(st, 0) + 1
        return {"items": items, "count": len(items), "counts": counts}
    except Exception as exc:  # noqa: BLE001
        logger.exception("list_candidates failed")
        return {"items": [], "count": 0, "error": str(exc)}


class CandidateActionBody(BaseModel):
    limit: int = 30
    join: bool = False


@router.post("/candidates/{cid}/accept")
def accept_candidate(
    cid: int,
    body: CandidateActionBody = CandidateActionBody(),
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    """Оператор одобряет кандидата → (опц. вступление) → реальный сбор канала.
    Найденные в нём новые каналы автоматически пополняют очередь (рекурсия)."""
    _ensure_tables()
    try:
        from app.collectors import telegram as tg
        from app.models_ops import DiscoveryCandidate

        c = db.get(DiscoveryCandidate, cid)
        if c is None:
            return {"status": "not_found"}
        if c.entity_type not in ("telegram_channel", "telegram_user"):
            return {"status": "error", "error": "Собирать можно только telegram-каналы/пользователей"}

        channel = "@" + c.entity_value.lstrip("@")
        join_result = None
        if body.join:
            join_result = tg.join(channel)
            if join_result.get("status") == "flood_wait":
                return {"status": "flood_wait", "seconds": join_result.get("seconds"),
                        "error": "Telegram просит подождать (анти-бан). Повторите позже."}

        res = tg.run(channel, limit=max(1, min(int(body.limit or 30), 100)))
        ok = res.get("status") == "ok"
        c.status = "collected" if ok else "accepted"
        c.collected_by = (user or {}).get("username") or "operator"
        c.collected_at = datetime.utcnow()
        db.add(ActivityEvent(
            kind="system", actor="discovery", case_id=None,
            message=f"Оператор принял кандидата {channel}: сбор={res.get('status')}, "
                    f"кейсов={res.get('cases_created', 0)}, новых кандидатов={res.get('candidates_queued', 0)}",
            meta={"candidate_id": cid, "channel": channel, "join": join_result,
                  "collect_status": res.get("status")},
        ))
        db.commit()
        return {
            "status": "ok",
            "candidate_status": c.status,
            "join": join_result,
            "collect": {
                "status": res.get("status"),
                "reason": res.get("reason"),
                "messages": res.get("message_count", 0),
                "cases_created": res.get("cases_created", 0),
                "candidates_queued": res.get("candidates_queued", 0),
            },
        }
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("accept_candidate failed")
        return {"status": "error", "error": str(exc)[:200]}


@router.post("/candidates/{cid}/reject")
def reject_candidate(
    cid: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    _ensure_tables()
    try:
        from app.models_ops import DiscoveryCandidate

        c = db.get(DiscoveryCandidate, cid)
        if c is None:
            return {"status": "not_found"}
        c.status = "rejected"
        db.commit()
        return {"status": "rejected", "id": cid}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("reject_candidate failed")
        return {"status": "error", "error": str(exc)}

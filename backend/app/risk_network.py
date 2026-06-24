"""§11 — сетевой риск-сигнал из РЕАЛЬНОГО графа (а не из сидов).

Для каждого кейса оценивает «место в графе» и «число связанных подозрительных
объектов»: связность (общие сущности/аккаунт с другими кейсами), связи с
высокорисковыми кейсами и подозрительными реквизитами. Сигнал добавляется к
контентной оценке ОГРАНИЧЕННО и ИДЕМПОТЕНТНО (через Case.content_risk), не затирая
оценку OpenAI assess.
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.models import Account, Case, CaseEntity, Entity, Video

logger = logging.getLogger("amw.risk_network")

# Максимальная прибавка к риску за сетевую позицию (контент остаётся ведущим).
MAX_NETWORK_BOOST = 20.0
HIGH_RISK = 70.0


def compute_network_signals(db: Session) -> dict[str, float]:
    """Возвращает {case_id: network_signal 0..100} из текущего графа кейсов."""
    cases = db.query(Case.id, Case.risk_score, Case.content_risk, Case.video_id).all()
    if not cases:
        return {}
    # Порог «высокорисковых соседей» считаем по СТАБИЛЬНОЙ контентной оценке
    # (content_risk), а не по risk_score — иначе сетевой буст влияет сам на себя
    # и пересчёт перестаёт быть идемпотентным.
    case_risk = {c.id: (c.content_risk if c.content_risk is not None else (c.risk_score or 0.0)) for c in cases}

    case_ents: dict[str, set] = {}
    ent_cases: dict[str, set] = {}
    for cid, eid in db.query(CaseEntity.case_id, CaseEntity.entity_id).all():
        case_ents.setdefault(cid, set()).add(eid)
        ent_cases.setdefault(eid, set()).add(cid)

    ent_risk = {e.id: (e.risk or 0.0) for e in db.query(Entity.id, Entity.risk).all()}

    vid_acc = {v.id: v.account_id for v in db.query(Video.id, Video.account_id).all()}
    case_acc = {c.id: vid_acc.get(c.video_id) for c in cases}
    acc_cases: dict[str, set] = {}
    for cid, acc in case_acc.items():
        if acc:
            acc_cases.setdefault(acc, set()).add(cid)

    signals: dict[str, float] = {}
    for c in cases:
        cid = c.id
        ents = case_ents.get(cid, set())
        neighbors: set = set()
        for e in ents:
            neighbors |= ent_cases.get(e, set())
        acc = case_acc.get(cid)
        if acc:
            neighbors |= acc_cases.get(acc, set())
        neighbors.discard(cid)

        degree = len(neighbors)
        high_risk_neighbors = sum(1 for n in neighbors if case_risk.get(n, 0) >= HIGH_RISK)
        high_risk_entities = sum(1 for e in ents if ent_risk.get(e, 0) >= HIGH_RISK)

        sig = (
            min(degree, 12) * 2.5          # связность в графе (центральность) → ≤30
            + min(high_risk_neighbors, 8) * 5.0   # связи с подозрительными кейсами → ≤40
            + min(high_risk_entities, 6) * 5.0    # подозрительные реквизиты в кейсе → ≤30
        )
        signals[cid] = round(min(100.0, sig), 1)
    return signals


def recompute_all(db: Session) -> dict:
    """Пересчитывает сетевой канал и итоговый риск для всех кейсов.

    Идемпотентно: фиксирует контентную оценку в content_risk при первом проходе,
    затем total = min(100, content_risk + network_signal * MAX_NETWORK_BOOST/100).
    """
    from app.risk_engine import priority_for, severity_for

    signals = compute_network_signals(db)
    if not signals:
        return {"updated": 0, "cases": 0}

    rows = db.query(Case).all()
    updated = 0
    boosted = 0
    for c in rows:
        # Контентная оценка фиксируется один раз (до сетевого вклада).
        if c.content_risk is None:
            c.content_risk = float(c.risk_score or 0.0)
        net = signals.get(c.id, 0.0)
        c.risk_network = net
        boost = round(net * (MAX_NETWORK_BOOST / 100.0), 1)
        total = min(100.0, round((c.content_risk or 0.0) + boost, 1))
        if abs(total - (c.risk_score or 0.0)) >= 0.1:
            updated += 1
        if boost >= 1.0:
            boosted += 1
        c.risk_score = total
        c.severity = severity_for(total)
        c.priority = priority_for(total)
    db.commit()
    logger.info("network risk recompute: %d cases, %d updated, %d boosted", len(rows), updated, boosted)
    return {"cases": len(rows), "updated": updated, "boosted": boosted, "max_boost": MAX_NETWORK_BOOST}

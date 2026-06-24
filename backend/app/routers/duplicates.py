"""Детекция дубликатов/перезаливов и атрибуция операторов.

Этот роутер ТОЛЬКО читает данные и не изменяет существующие таблицы
(additive-only). Все пользовательские строки на русском языке.

- GET /cases/{case_id}/duplicates — похожие перезаливы по перцептивному
  хешу (расстояние Хэмминга <= 10).
- GET /operators — кластеризация аккаунтов/кампаний в "операторов" по
  общим реквизитам (кошельки / Telegram / домены) и совпадающим phash.

Все ошибки обрабатываются graceful: HTTP 200 + JSON с пустыми коллекциями
и пояснением на русском.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, Campaign, Case, CaseEntity, Entity, Video
from app.models_media import MediaHash
from app.providers.phash import hamming

logger = logging.getLogger("amw.duplicates")

router = APIRouter(tags=["duplicates"])

# Порог расстояния Хэмминга: <= 10 считаем перезаливом одного ролика.
_DUP_THRESHOLD = 10

# Типы сущностей, которые считаем "общими реквизитами" оператора.
_SHARED_TYPES = {"wallet": "кошельки", "telegram": "telegram", "website": "домены"}


def _similarity_pct(distance: int) -> int:
    """Перевести расстояние Хэмминга в процент схожести (0..100)."""
    return round((64 - distance) / 64 * 100)


# ---------------------------------------------------------------------------
# GET /cases/{case_id}/duplicates
# ---------------------------------------------------------------------------
@router.get("/cases/{case_id}/duplicates")
def case_duplicates(case_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Найти кейсы-перезаливы по перцептивному хешу данного кейса."""
    try:
        # phash целевого кейса: ищем по case_id, иначе по video_id кейса.
        target_hashes: list[MediaHash] = (
            db.query(MediaHash).filter(MediaHash.case_id == case_id).all()
        )
        target_video_id: str | None = None
        if not target_hashes:
            case = db.query(Case).filter(Case.id == case_id).first()
            if case is not None:
                target_video_id = case.video_id
                target_hashes = (
                    db.query(MediaHash)
                    .filter(MediaHash.video_id == case.video_id)
                    .all()
                )

        target_phashes = [h.phash for h in target_hashes if h.phash]
        if not target_phashes:
            return {
                "items": [],
                "note": "Перцептивный хеш недоступен (нет изображения)",
            }

        # Все остальные хеши (исключая сам кейс и его видео).
        others: list[MediaHash] = db.query(MediaHash).all()

        # Лучшее (минимальное) расстояние на кейс/видео.
        best: dict[str, dict[str, Any]] = {}
        for mh in others:
            if not mh.phash:
                continue
            if mh.case_id and mh.case_id == case_id:
                continue
            if target_video_id and mh.video_id == target_video_id and not mh.case_id:
                # тот же ролик целевого кейса
                continue
            if mh.video_id and target_video_id and mh.video_id == target_video_id:
                continue

            # минимальное расстояние до любого из целевых phash
            dist = min((hamming(tp, mh.phash) for tp in target_phashes), default=64)
            if dist > _DUP_THRESHOLD:
                continue

            key = mh.case_id or f"video:{mh.video_id}"
            prev = best.get(key)
            if prev is None or dist < prev["distance"]:
                best[key] = {
                    "case_id": mh.case_id,
                    "video_id": mh.video_id,
                    "distance": dist,
                }

        # Обогащение именем аккаунта.
        items: list[dict[str, Any]] = []
        for rec in best.values():
            account_name = _account_for_video(db, rec["video_id"])
            items.append(
                {
                    "case_id": rec["case_id"],
                    "video_id": rec["video_id"],
                    "account": account_name,
                    "distance": rec["distance"],
                    "similarity_pct": _similarity_pct(rec["distance"]),
                }
            )

        items.sort(key=lambda x: x["distance"])
        return {"items": items}
    except Exception as exc:  # noqa: BLE001
        logger.warning("case_duplicates failed: %s", exc)
        return {
            "items": [],
            "note": "Не удалось вычислить дубликаты",
        }


def _account_for_video(db: Session, video_id: str | None) -> str | None:
    """Вернуть человекочитаемое имя аккаунта по video_id."""
    if not video_id:
        return None
    try:
        video = db.query(Video).filter(Video.id == video_id).first()
        if video is None or not video.account_id:
            return None
        acc = db.query(Account).filter(Account.id == video.account_id).first()
        if acc is None:
            return video.account_id
        return acc.username or acc.display_name or acc.id
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# GET /operators
# ---------------------------------------------------------------------------
@router.get("/operators")
def operators(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Атрибуция операторов: кластеры аккаунтов, связанных общими
    реквизитами (кошельки / Telegram / домены) и/или перезаливами (phash).
    """
    try:
        # ------------------------------------------------------------------
        # 1. Карта video_id -> account_id и account_id -> метаданные.
        # ------------------------------------------------------------------
        videos: list[Video] = db.query(Video).all()
        video_to_account: dict[str, str] = {
            v.id: v.account_id for v in videos if v.account_id
        }
        video_to_campaign: dict[str, str | None] = {v.id: v.campaign_id for v in videos}

        accounts: dict[str, Account] = {a.id: a for a in db.query(Account).all()}
        campaigns: dict[str, Campaign] = {c.id: c for c in db.query(Campaign).all()}

        # ------------------------------------------------------------------
        # 2. case_id -> account_id (через видео кейса).
        # ------------------------------------------------------------------
        cases: list[Case] = db.query(Case).all()
        case_to_account: dict[str, str] = {}
        case_to_risk: dict[str, float] = {}
        for c in cases:
            acc = video_to_account.get(c.video_id)
            if acc:
                case_to_account[c.id] = acc
            case_to_risk[c.id] = float(c.risk_score or 0.0)

        # ------------------------------------------------------------------
        # 3. Общие сущности: entity -> множество аккаунтов (через кейсы).
        # ------------------------------------------------------------------
        entities: dict[str, Entity] = {e.id: e for e in db.query(Entity).all()}
        case_entities: list[CaseEntity] = db.query(CaseEntity).all()

        entity_to_accounts: dict[str, set[str]] = defaultdict(set)
        for ce in case_entities:
            acc = case_to_account.get(ce.case_id)
            if acc:
                entity_to_accounts[ce.entity_id].add(acc)

        # ------------------------------------------------------------------
        # 4. Построение графа связей между аккаунтами.
        # ------------------------------------------------------------------
        try:
            import networkx as nx  # lazy
        except Exception as exc:  # noqa: BLE001
            logger.warning("networkx unavailable: %s", exc)
            return {
                "operators": [],
                "note": "Анализ операторов недоступен (networkx)",
            }

        graph = nx.Graph()
        for acc_id in accounts:
            graph.add_node(acc_id)

        # Рёбра по общим сущностям + учёт, какие реквизиты их связали.
        # pair (a,b) -> dict(types -> set(values))
        edge_shared: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(
            lambda: defaultdict(set)
        )
        edge_reposts: dict[tuple[str, str], int] = defaultdict(int)

        for ent_id, acc_set in entity_to_accounts.items():
            if len(acc_set) < 2:
                continue
            ent = entities.get(ent_id)
            if ent is None or ent.type not in _SHARED_TYPES:
                continue
            acc_list = sorted(acc_set)
            for i in range(len(acc_list)):
                for j in range(i + 1, len(acc_list)):
                    a, b = acc_list[i], acc_list[j]
                    graph.add_edge(a, b)
                    edge_shared[(a, b)][ent.type].add(ent.value)

        # ------------------------------------------------------------------
        # 5. Рёбра по совпадающим phash (перезаливы).
        # ------------------------------------------------------------------
        hashes: list[MediaHash] = db.query(MediaHash).all()
        # Группируем хеши вместе с аккаунтом-владельцем.
        hash_records: list[tuple[str, str]] = []  # (account_id, phash)
        for mh in hashes:
            if not mh.phash:
                continue
            acc = video_to_account.get(mh.video_id)
            if acc:
                hash_records.append((acc, mh.phash))

        for i in range(len(hash_records)):
            acc_i, ph_i = hash_records[i]
            for j in range(i + 1, len(hash_records)):
                acc_j, ph_j = hash_records[j]
                if acc_i == acc_j:
                    continue
                if hamming(ph_i, ph_j) <= _DUP_THRESHOLD:
                    a, b = sorted((acc_i, acc_j))
                    graph.add_edge(a, b)
                    edge_reposts[(a, b)] += 1

        # ------------------------------------------------------------------
        # 6. Связные компоненты -> операторы (кластеры из >= 2 аккаунтов).
        # ------------------------------------------------------------------
        operators_out: list[dict[str, Any]] = []
        op_idx = 0
        for component in nx.connected_components(graph):
            comp_accounts = sorted(component)
            # Кластер интересен, только если есть хотя бы одно ребро
            # (>= 2 связанных аккаунта).
            if len(comp_accounts) < 2:
                continue
            comp_set = set(comp_accounts)

            shared_wallets: set[str] = set()
            shared_telegram: set[str] = set()
            shared_domains: set[str] = set()
            reposts = 0

            for (a, b), types in edge_shared.items():
                if a in comp_set and b in comp_set:
                    shared_wallets |= types.get("wallet", set())
                    shared_telegram |= types.get("telegram", set())
                    shared_domains |= types.get("website", set())
            for (a, b), cnt in edge_reposts.items():
                if a in comp_set and b in comp_set:
                    reposts += cnt

            # Кампании (сети), связанные с аккаунтами кластера.
            network_ids: set[str] = set()
            cluster_cases = 0
            risks: list[float] = []
            for c in cases:
                acc = case_to_account.get(c.id)
                if acc and acc in comp_set:
                    cluster_cases += 1
                    risks.append(case_to_risk.get(c.id, 0.0))
                    cid = video_to_campaign.get(c.video_id)
                    if cid:
                        network_ids.add(cid)

            network_names = sorted(
                campaigns[cid].name for cid in network_ids if cid in campaigns
            )

            account_labels = [
                (
                    accounts[a].username
                    or accounts[a].display_name
                    or a
                )
                if a in accounts
                else a
                for a in comp_accounts
            ]

            risk_avg = round(sum(risks) / len(risks), 1) if risks else 0.0

            op_idx += 1
            operators_out.append(
                {
                    "id": f"op-{op_idx}",
                    "accounts": account_labels,
                    "networks": network_names,
                    "shared_wallets": sorted(shared_wallets),
                    "shared_telegram": sorted(shared_telegram),
                    "reposts": reposts,
                    "cases": cluster_cases,
                    "risk_avg": risk_avg,
                }
            )

        # Сортировка: крупнейшие/рискованные операторы сверху.
        operators_out.sort(
            key=lambda o: (len(o["accounts"]), o["risk_avg"]), reverse=True
        )
        return {"operators": operators_out}
    except Exception as exc:  # noqa: BLE001
        logger.warning("operators failed: %s", exc)
        return {
            "operators": [],
            "note": "Не удалось выполнить атрибуцию операторов",
        }

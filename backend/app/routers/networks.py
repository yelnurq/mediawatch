"""Мошеннические сети (Fraud Networks).

Представляет Campaign как полнопрофильную "Мошенническую сеть" в стиле
Palantir Gotham / IBM i2: с агрегированными аккаунтами, видео, сущностями
(telegram / сайты / кошельки / телефоны / email), оценкой охвата и
таймлайном эволюции сети.

Этот роутер ТОЛЬКО читает данные и не изменяет существующие таблицы.
Все пользовательские строки на русском языке.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, Campaign, Case, CaseEntity, Entity, Video

router = APIRouter(tags=["networks"])


# ---------------------------------------------------------------------------
# Локализация типов сущностей
# ---------------------------------------------------------------------------
_ENTITY_TYPE_RU = {
    "telegram": "Telegram",
    "website": "Веб-сайт",
    "wallet": "Криптокошелёк",
    "phone": "Телефон",
    "email": "Email",
}

# Типы сущностей, которые мы группируем в профиле сети
_GROUPED_TYPES = ["telegram", "website", "wallet", "phone", "email"]


def _iso(dt: Any) -> str | None:
    """Безопасно сериализовать дату/время в ISO-строку."""
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return dt.isoformat()
    try:
        return str(dt)
    except Exception:
        return None


def _collect_campaign_data(camp: Campaign, db: Session) -> dict:
    """Собрать все связанные данные кампании (сети) одним проходом."""
    videos = db.query(Video).filter(Video.campaign_id == camp.id).all()
    video_ids = [v.id for v in videos]
    acc_ids = {v.account_id for v in videos if v.account_id}

    cases = (
        db.query(Case).filter(Case.video_id.in_(video_ids)).all() if video_ids else []
    )
    case_ids = [c.id for c in cases]
    video_to_case = {c.video_id: c.id for c in cases}

    # Связки case<->entity для всей сети
    case_entities = (
        db.query(CaseEntity).filter(CaseEntity.case_id.in_(case_ids)).all()
        if case_ids
        else []
    )
    ent_ids = {ce.entity_id for ce in case_entities}
    entities = (
        db.query(Entity).filter(Entity.id.in_(ent_ids)).all() if ent_ids else []
    )
    accounts = (
        db.query(Account).filter(Account.id.in_(acc_ids)).all() if acc_ids else []
    )

    return {
        "videos": videos,
        "video_ids": video_ids,
        "acc_ids": acc_ids,
        "accounts": accounts,
        "cases": cases,
        "case_ids": case_ids,
        "video_to_case": video_to_case,
        "entities": entities,
    }


def _entity_counts_by_type(entities: list[Entity]) -> dict[str, int]:
    counts: dict[str, int] = {t: 0 for t in _GROUPED_TYPES}
    for e in entities:
        counts[e.type] = counts.get(e.type, 0) + 1
    return counts


def _estimated_reach(camp: Campaign, videos: list[Video], accounts: list[Account]) -> int:
    """Оценка охвата сети (охват).

    Базируется на сохранённой оценке кампании, но не ниже суммы просмотров
    видео и подписчиков аккаунтов — чтобы значение всегда было осмысленным.
    """
    views = sum(int(v.views or 0) for v in videos)
    followers = sum(int(a.followers or 0) for a in accounts)
    derived = views + followers
    stored = int(camp.estimated_reach or 0)
    return max(stored, derived)


def _summary(camp: Campaign, data: dict) -> dict:
    """Краткая агрегированная карточка сети для списка."""
    videos = data["videos"]
    accounts = data["accounts"]
    entities = data["entities"]
    counts = _entity_counts_by_type(entities)
    return {
        "id": camp.id,
        "name": camp.name,
        "category": camp.category,
        "risk": camp.risk,
        "status": camp.status,
        "estimated_reach": _estimated_reach(camp, videos, accounts),
        "first_seen": _iso(camp.first_seen),
        "last_seen": _iso(camp.last_seen),
        "account_count": len(data["acc_ids"]),
        "video_count": len(videos),
        "entity_count": len(entities),
        "case_count": len(data["case_ids"]),
        "entity_counts": counts,
        "telegram_count": counts.get("telegram", 0),
        "website_count": counts.get("website", 0),
        "wallet_count": counts.get("wallet", 0),
        "phone_count": counts.get("phone", 0),
        "email_count": counts.get("email", 0),
        "explanation": camp.explanation or "",
    }


def _build_timeline(camp: Campaign, data: dict) -> list[dict]:
    """Таймлайн эволюции сети: первое видео, первый telegram/сайт/кошелёк,
    индикатор реферальной схемы и динамика роста."""
    events: list[dict] = []

    # Старт наблюдения за сетью
    if camp.first_seen is not None:
        events.append(
            {
                "date": _iso(camp.first_seen),
                "title": "Сеть зафиксирована",
                "detail": f"Мошенническая сеть «{camp.name}» впервые попала в поле наблюдения.",
            }
        )

    videos = sorted(
        data["videos"],
        key=lambda v: v.publish_date or datetime.min,
    )

    # Первое видео сети
    if videos:
        first_v = videos[0]
        events.append(
            {
                "date": _iso(first_v.publish_date),
                "title": "Первое видео сети",
                "detail": (
                    f"Опубликовано видео «{first_v.title}» на платформе "
                    f"{first_v.platform} (просмотров: {int(first_v.views or 0):,})."
                ).replace(",", " "),
            }
        )

    # Первое появление сущностей каждого ключевого типа
    entities = data["entities"]
    first_by_type: dict[str, Entity] = {}
    for e in sorted(entities, key=lambda x: x.first_seen or datetime.min):
        if e.type in _GROUPED_TYPES and e.type not in first_by_type:
            first_by_type[e.type] = e

    type_titles = {
        "telegram": ("Первый Telegram-канал", "канал/контакт"),
        "website": ("Первый веб-сайт", "ресурс"),
        "wallet": ("Первый криптокошелёк", "кошелёк для приёма средств"),
        "phone": ("Первый телефонный контакт", "номер"),
        "email": ("Первый email-контакт", "адрес"),
    }
    for t in ["telegram", "website", "wallet", "phone", "email"]:
        e = first_by_type.get(t)
        if e is None:
            continue
        title, label = type_titles[t]
        events.append(
            {
                "date": _iso(e.first_seen),
                "title": title,
                "detail": f"Зафиксирован {label}: {e.value}.",
            }
        )

    # Индикатор реферальной схемы: несколько аккаунтов + общий канал/кошелёк
    counts = _entity_counts_by_type(entities)
    acc_n = len(data["acc_ids"])
    shared_channels = counts.get("telegram", 0)
    shared_wallets = counts.get("wallet", 0)
    if acc_n >= 2 and (shared_channels >= 1 or shared_wallets >= 1):
        ref_date = _iso(camp.first_seen)
        if videos:
            ref_date = _iso(videos[min(1, len(videos) - 1)].publish_date)
        events.append(
            {
                "date": ref_date,
                "title": "Признаки реферальной схемы",
                "detail": (
                    f"Обнаружена координация: {acc_n} аккаунт(ов) направляют "
                    f"аудиторию на общие точки сбора "
                    f"(Telegram: {shared_channels}, кошельки: {shared_wallets}). "
                    "Характерно для реферальной/партнёрской мошеннической модели."
                ),
            }
        )

    # Динамика роста — сравнение раннего и позднего объёма просмотров
    if len(videos) >= 2:
        mid = len(videos) // 2
        early = sum(int(v.views or 0) for v in videos[:mid]) or 0
        late = sum(int(v.views or 0) for v in videos[mid:]) or 0
        if early > 0:
            growth = (late - early) / early * 100.0
            trend = "рост" if growth >= 0 else "спад"
            detail = (
                f"Динамика охвата: {trend} {abs(growth):.0f}% между ранней и "
                f"поздней фазами активности сети."
            )
        else:
            detail = (
                f"Активность сети наращивается: поздняя фаза дала "
                f"{int(late):,} просмотров.".replace(",", " ")
            )
        last_v = videos[-1]
        events.append(
            {
                "date": _iso(last_v.publish_date),
                "title": "Динамика роста сети",
                "detail": detail,
            }
        )

    # Последняя активность
    if camp.last_seen is not None:
        events.append(
            {
                "date": _iso(camp.last_seen),
                "title": "Последняя активность",
                "detail": (
                    f"Текущий статус сети: {camp.status}. "
                    f"Всего видео: {len(data['videos'])}, аккаунтов: {acc_n}."
                ),
            }
        )

    # Сортировка по дате (None — в конец)
    events.sort(key=lambda ev: ev.get("date") or "9999")
    return events


def _build_explanation(camp: Campaign, data: dict) -> str:
    """Сформировать осмысленное русское объяснение профиля сети."""
    if camp.explanation:
        return camp.explanation
    counts = _entity_counts_by_type(data["entities"])
    return (
        f"Мошенническая сеть «{camp.name}» (категория: {camp.category}) объединяет "
        f"{len(data['acc_ids'])} аккаунт(ов) и {len(data['videos'])} видео. "
        f"Точки сбора жертв: Telegram — {counts.get('telegram', 0)}, "
        f"сайтов — {counts.get('website', 0)}, кошельков — {counts.get('wallet', 0)}. "
        f"Уровень риска: {camp.risk:.0f}/100."
    )


@router.get("/networks")
def list_networks(db: Session = Depends(get_db)):
    """Список мошеннических сетей с агрегированными метриками."""
    try:
        camps = db.query(Campaign).order_by(Campaign.risk.desc()).all()
        items = []
        for c in camps:
            try:
                data = _collect_campaign_data(c, db)
                items.append(_summary(c, data))
            except Exception:
                # Не роняем весь список из-за одной проблемной сети
                items.append(
                    {
                        "id": c.id,
                        "name": c.name,
                        "category": c.category,
                        "risk": c.risk,
                        "status": c.status,
                        "estimated_reach": int(c.estimated_reach or 0),
                        "first_seen": _iso(c.first_seen),
                        "last_seen": _iso(c.last_seen),
                        "account_count": 0,
                        "video_count": 0,
                        "entity_count": 0,
                        "case_count": 0,
                        "entity_counts": {t: 0 for t in _GROUPED_TYPES},
                        "telegram_count": 0,
                        "website_count": 0,
                        "wallet_count": 0,
                        "phone_count": 0,
                        "email_count": 0,
                        "explanation": c.explanation or "",
                    }
                )
        return {"items": items}
    except Exception as exc:  # noqa: BLE001
        return {"items": [], "error": f"Не удалось загрузить сети: {exc}"}


@router.get("/networks/{network_id}")
def network_detail(network_id: str, db: Session = Depends(get_db)):
    """Полный профиль мошеннической сети."""
    try:
        camp = db.get(Campaign, network_id)
        if camp is None:
            raise HTTPException(404, "Сеть не найдена")

        data = _collect_campaign_data(camp, db)
        videos = data["videos"]
        accounts = data["accounts"]
        entities = data["entities"]
        video_to_case = data["video_to_case"]

        # Группировка сущностей по типам (значения по всей сети)
        grouped: dict[str, list[dict]] = {t: [] for t in _GROUPED_TYPES}
        seen_values: dict[str, set] = {t: set() for t in _GROUPED_TYPES}
        for e in sorted(entities, key=lambda x: x.risk or 0, reverse=True):
            if e.type not in grouped:
                continue
            if e.value in seen_values[e.type]:
                continue
            seen_values[e.type].add(e.value)
            grouped[e.type].append(
                {
                    "id": e.id,
                    "value": e.value,
                    "risk": e.risk,
                    "first_seen": _iso(e.first_seen),
                    "last_seen": _iso(e.last_seen),
                    "notes": e.notes or "",
                }
            )

        counts = _entity_counts_by_type(entities)

        profile = {
            "id": camp.id,
            "name": camp.name,
            "category": camp.category,
            "risk": camp.risk,
            "status": camp.status,
            "estimated_reach": _estimated_reach(camp, videos, accounts),
            "first_seen": _iso(camp.first_seen),
            "last_seen": _iso(camp.last_seen),
            "account_count": len(data["acc_ids"]),
            "video_count": len(videos),
            "entity_count": len(entities),
            "case_count": len(data["case_ids"]),
            "entity_counts": counts,
            "explanation": _build_explanation(camp, data),
            "accounts": [
                {
                    "id": a.id,
                    "username": a.username,
                    "display_name": a.display_name,
                    "platform": a.platform,
                    "followers": a.followers,
                    "avg_risk": a.avg_risk,
                    "verified": a.verified,
                    "country": a.country,
                    "city": a.city,
                }
                for a in accounts
            ],
            "videos": [
                {
                    "id": v.id,
                    "title": v.title,
                    "platform": v.platform,
                    "views": v.views,
                    "likes": v.likes,
                    "shares": v.shares,
                    "duration_seconds": v.duration_seconds,
                    "publish_date": _iso(v.publish_date),
                    "thumbnail_color": v.thumbnail_color,
                    "analysis_status": v.analysis_status,
                    "case_id": video_to_case.get(v.id),
                }
                for v in sorted(
                    videos, key=lambda x: x.publish_date or datetime.min, reverse=True
                )
            ],
            # Сгруппированные сущности (списки значений по всей сети)
            "telegram": grouped["telegram"],
            "websites": grouped["website"],
            "wallets": grouped["wallet"],
            "phones": grouped["phone"],
            "emails": grouped["email"],
            "timeline": _build_timeline(camp, data),
        }
        return profile
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        return {
            "id": network_id,
            "name": "",
            "category": "",
            "risk": 0,
            "status": "unknown",
            "estimated_reach": 0,
            "account_count": 0,
            "video_count": 0,
            "entity_count": 0,
            "accounts": [],
            "videos": [],
            "telegram": [],
            "websites": [],
            "wallets": [],
            "phones": [],
            "emails": [],
            "timeline": [],
            "explanation": f"Не удалось построить профиль сети: {exc}",
        }

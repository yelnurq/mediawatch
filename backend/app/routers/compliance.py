"""Комплаенс: проверка лицензирования операторов и генерация официальных жалоб.

Additive-only. Все ответы — graceful JSON (HTTP 200). Тяжёлые/сетевые вызовы
(OpenAI) — лениво и через try/except; при недоступности ключа используется
детерминированный русский шаблон.

Данные:
  app/data/regulators.json         — регуляторы по странам (юрисдикция).
  app/data/licensed_operators.json — белый список лицензированных операторов
                                      + список брендов высокого риска.
"""
from __future__ import annotations

import json
import logging
import os

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, Case, CaseEntity, Entity, Video

logger = logging.getLogger("amw.compliance")

router = APIRouter(tags=["compliance"])

# ---------------------------------------------------------------------------
# Справочные данные (загрузка один раз, рядом с app/data)
# ---------------------------------------------------------------------------
_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")


def _load_json(name: str) -> dict:
    try:
        with open(os.path.join(_DATA_DIR, name), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as exc:  # noqa: BLE001
        logger.warning("compliance: не удалось загрузить %s: %s", name, exc)
        return {}


_REGULATORS = _load_json("regulators.json")
_OPERATORS = _load_json("licensed_operators.json")

CATEGORY_RU = {
    "Investment Fraud": "Инвестиционное мошенничество",
    "Pyramid Scheme": "Финансовая пирамида",
    "Illegal Gambling": "Нелегальный гэмблинг",
    "Crypto Scam": "Криптомошенничество",
    "Giveaway Scam": "Мошеннические розыгрыши",
}

# Категории, для которых требуется лицензия оператора (гэмблинг / инвестиции).
_LICENSABLE = {"Illegal Gambling", "Investment Fraud", "Pyramid Scheme", "Crypto Scam"}


def _category_ru(cat: str) -> str:
    return CATEGORY_RU.get(cat or "", cat or "Не определена")


def _licensed_set() -> set[str]:
    return {str(x).strip().lower() for x in (_OPERATORS.get("licensed") or [])}


def _high_risk_list() -> list[str]:
    return [str(x) for x in (_OPERATORS.get("high_risk_brands") or [])]


# ---------------------------------------------------------------------------
# Извлечение брендов кейса
# ---------------------------------------------------------------------------
def _extract_brands(case: Case) -> list[str]:
    """Бренды из detected_objects (метки вида "Бренд: X") и из категории/сводки.

    Возвращает уникальный упорядоченный список.
    """
    brands: list[str] = []
    seen: set[str] = set()

    def _add(name: str) -> None:
        name = (name or "").strip()
        key = name.lower()
        if name and key not in seen:
            seen.add(key)
            brands.append(name)

    for obj in (case.detected_objects or []):
        label = ""
        if isinstance(obj, dict):
            label = str(obj.get("label") or obj.get("name") or obj.get("value") or "")
        else:
            label = str(obj)
        # Метки вида "Бренд: X" / "Brand: X"
        for prefix in ("бренд:", "brand:"):
            low = label.lower()
            idx = low.find(prefix)
            if idx >= 0:
                _add(label[idx + len(prefix):].strip())
                break

    # Сопоставление известных брендов высокого риска по тексту сводки/индикаторов.
    haystack = " ".join(
        [case.summary or "", case.category or ""]
        + [str(i) for i in (case.indicators or [])]
    ).lower()
    for brand in _high_risk_list() + (_OPERATORS.get("licensed") or []):
        if str(brand).lower() in haystack:
            _add(str(brand))

    return brands


def _jurisdiction(country: str) -> dict:
    code = (country or "").strip().upper()
    reg = _REGULATORS.get(code) or _REGULATORS.get("DEFAULT") or {}
    name = reg.get("gambling") or reg.get("name") or "Локальный регулятор"
    return {
        "country": code or "—",
        "regulator": name,
        "url": reg.get("url", ""),
    }


def _account_for_case(case: Case, db: Session) -> Account | None:
    video = db.get(Video, case.video_id) if case.video_id else None
    if video and video.account_id:
        return db.get(Account, video.account_id)
    return None


def _entities_for_case(case_id: str, db: Session) -> list[Entity]:
    rows = (
        db.query(Entity)
        .join(CaseEntity, CaseEntity.entity_id == Entity.id)
        .filter(CaseEntity.case_id == case_id)
        .all()
    )
    return rows


# ---------------------------------------------------------------------------
# GET /cases/{case_id}/license-check
# ---------------------------------------------------------------------------
@router.get("/cases/{case_id}/license-check")
def license_check(case_id: str, db: Session = Depends(get_db)):
    case = db.get(Case, case_id)
    if not case:
        return {
            "case_id": case_id,
            "licensed": None,
            "verdict": "Кейс не найден",
            "brands": [],
            "jurisdiction": _jurisdiction(""),
        }

    account = _account_for_case(case, db)
    country = account.country if account else (case.country or "")
    jurisdiction = _jurisdiction(country)

    brands = _extract_brands(case)
    licensed_set = _licensed_set()
    high_risk = _high_risk_list()
    high_risk_match = [b for b in brands if b.lower() in {h.lower() for h in high_risk}]

    licensable = (case.category or "") in _LICENSABLE

    if not licensable:
        return {
            "case_id": case_id,
            "category": case.category,
            "category_ru": _category_ru(case.category),
            "licensed": None,
            "verdict": "Лицензирование неприменимо для данной категории",
            "brands": brands,
            "high_risk_match": high_risk_match,
            "jurisdiction": jurisdiction,
        }

    # Лицензирован, если есть хотя бы один бренд из белого списка и нет брендов
    # высокого риска. Если бренды не определены — считаем нелицензионным (нет
    # подтверждения легальности).
    in_licensed = [b for b in brands if b.lower() in licensed_set]
    licensed = bool(in_licensed) and not high_risk_match

    if licensed:
        verdict = (
            "Бренд присутствует в реестре лицензированных операторов: "
            + ", ".join(in_licensed)
        )
    elif high_risk_match:
        verdict = (
            "Вероятно нелицензионный — обнаружены бренды высокого риска: "
            + ", ".join(high_risk_match)
        )
    else:
        verdict = "Вероятно нелицензионный — бренд отсутствует в реестре лицензированных операторов"

    return {
        "case_id": case_id,
        "category": case.category,
        "category_ru": _category_ru(case.category),
        "licensed": licensed,
        "verdict": verdict,
        "brands": brands,
        "high_risk_match": high_risk_match,
        "jurisdiction": jurisdiction,
    }


# ---------------------------------------------------------------------------
# POST /cases/{case_id}/complaint
# ---------------------------------------------------------------------------
class ComplaintRequest(BaseModel):
    target: str | None = "platform"  # "platform" | "regulator"


def _gather_evidence(case: Case, db: Session) -> dict:
    account = _account_for_case(case, db)
    video = db.get(Video, case.video_id) if case.video_id else None
    brands = _extract_brands(case)
    entities = _entities_for_case(case.id, db)
    return {
        "case_id": case.id,
        "category": case.category or "",
        "category_ru": _category_ru(case.category),
        "risk": round(float(case.risk_score or 0), 1),
        "severity": case.severity or "",
        "summary": case.summary or "",
        "indicators": [str(i) for i in (case.indicators or [])][:12],
        "brands": brands,
        "entities": [
            {"type": e.type, "value": e.value} for e in entities
        ][:20],
        "platform": getattr(video, "platform", "") if video else "",
        "url": getattr(video, "url", "") if video else "",
        "username": getattr(account, "username", "") if account else "",
        "country": account.country if account else (case.country or ""),
    }


def _fallback_complaint(target: str, ev: dict, jurisdiction: dict) -> str:
    """Детерминированный русский шаблон жалобы (без LLM)."""
    lines: list[str] = []
    ent_str = (
        "; ".join(f"{e['type']}: {e['value']}" for e in ev["entities"])
        or "не выявлены"
    )
    brands_str = ", ".join(ev["brands"]) or "не идентифицированы"
    ind_str = "\n".join(f"  - {i}" for i in ev["indicators"]) or "  - не указаны"

    if target == "regulator":
        lines.append(f"В {jurisdiction['regulator']}")
        if jurisdiction["url"]:
            lines.append(f"({jurisdiction['url']})")
        lines.append("")
        lines.append("ОБРАЩЕНИЕ о признаках противоправной деятельности")
        lines.append("")
        lines.append(
            "Уважаемые сотрудники регулятора! Направляем сведения о контенте в "
            "социальных сетях, имеющем признаки финансового правонарушения."
        )
    else:
        platform = ev["platform"] or "площадки"
        lines.append(f"В службу модерации {platform}")
        lines.append("")
        lines.append("ЗАПРОС НА БЛОКИРОВКУ КОНТЕНТА")
        lines.append("")
        lines.append(
            "Просим заблокировать указанный ниже контент, нарушающий правила "
            "сообщества и законодательство о финансовых услугах и рекламе."
        )

    lines.append("")
    lines.append("Сведения о контенте:")
    lines.append(f"  - Категория нарушения: {ev['category_ru']}")
    lines.append(f"  - Оценка риска: {ev['risk']}/100 (уровень: {ev['severity']})")
    if ev["platform"]:
        lines.append(f"  - Платформа: {ev['platform']}")
    if ev["username"]:
        lines.append(f"  - Аккаунт: @{ev['username']}")
    if ev["url"]:
        lines.append(f"  - Ссылка: {ev['url']}")
    lines.append(f"  - Упомянутые бренды/операторы: {brands_str}")
    lines.append("")
    lines.append("Краткое описание:")
    lines.append(f"  {ev['summary'] or 'Описание формируется по результатам анализа.'}")
    lines.append("")
    lines.append("Выявленные признаки нарушения:")
    lines.append(ind_str)
    lines.append("")
    lines.append(f"Связанные цифровые следы (каналы/кошельки/сайты): {ent_str}")
    lines.append("")
    lines.append(
        "Просим рассмотреть обращение и принять меры в рамках компетенции. "
        f"Идентификатор дела в системе мониторинга: {ev['case_id']}."
    )
    lines.append("")
    lines.append("С уважением, аналитическая служба мониторинга AI Media Watch.")
    return "\n".join(lines)


@router.post("/cases/{case_id}/complaint")
def generate_complaint(
    case_id: str,
    body: ComplaintRequest | None = None,
    db: Session = Depends(get_db),
):
    target = (body.target if body else None) or "platform"
    if target not in ("platform", "regulator"):
        target = "platform"

    case = db.get(Case, case_id)
    if not case:
        return {
            "case_id": case_id,
            "target": target,
            "jurisdiction": _jurisdiction(""),
            "text": "Кейс не найден.",
            "mode": "fallback",
        }

    ev = _gather_evidence(case, db)
    jurisdiction = _jurisdiction(ev["country"])

    text = ""
    mode = "fallback"

    # Лениво пробуем OpenAI; при любой ошибке — детерминированный шаблон.
    try:
        from app.providers import openai_llm

        if openai_llm.available():
            if target == "regulator":
                sys = (
                    "Ты — юрист-аналитик службы финансового мониторинга. Составь официальное "
                    "обращение НА РУССКОМ языке в профильный регулятор о контенте с признаками "
                    "финансового правонарушения. Деловой стиль, без выдумок: используй только "
                    "предоставленные факты. Структура: адресат, суть обращения, факты и доказательства, "
                    "просьба о принятии мер в рамках компетенции."
                )
            else:
                sys = (
                    "Ты — специалист по комплаенсу. Составь официальный запрос НА РУССКОМ языке "
                    "в службу модерации социальной площадки (Instagram/TikTok) на блокировку "
                    "контента, нарушающего правила сообщества и законодательство о рекламе финансовых "
                    "услуг. Деловой стиль, только предоставленные факты. Структура: адресат, требование "
                    "о блокировке, описание контента и нарушений, ссылка/аккаунт, обоснование."
                )
            ent_str = "; ".join(
                f"{e['type']}: {e['value']}" for e in ev["entities"]
            ) or "не выявлены"
            usr = (
                f"Адресат-регулятор: {jurisdiction['regulator']} ({jurisdiction['url']}); "
                f"страна: {jurisdiction['country']}.\n"
                f"Категория нарушения: {ev['category_ru']}.\n"
                f"Оценка риска: {ev['risk']}/100, уровень {ev['severity']}.\n"
                f"Платформа: {ev['platform'] or '—'}; аккаунт: {ev['username'] or '—'}; "
                f"ссылка: {ev['url'] or '—'}.\n"
                f"Бренды/операторы: {', '.join(ev['brands']) or 'не идентифицированы'}.\n"
                f"Краткое описание контента: {ev['summary'] or '—'}.\n"
                f"Признаки нарушения: {', '.join(ev['indicators']) or 'не указаны'}.\n"
                f"Цифровые следы: {ent_str}.\n"
                f"Идентификатор дела: {ev['case_id']}."
            )
            r = openai_llm.chat(sys, usr, temperature=0.2, max_tokens=900)
            if r.get("mode") == "real" and (r.get("text") or "").strip():
                text = r["text"].strip()
                mode = "real"
    except Exception as exc:  # noqa: BLE001
        logger.warning("complaint LLM failed: %s", exc)

    if not text:
        text = _fallback_complaint(target, ev, jurisdiction)
        mode = "fallback"

    return {
        "case_id": case_id,
        "target": target,
        "jurisdiction": jurisdiction,
        "text": text,
        "mode": mode,
        "evidence": {
            "category_ru": ev["category_ru"],
            "risk": ev["risk"],
            "severity": ev["severity"],
            "brands": ev["brands"],
            "entities": ev["entities"],
        },
    }

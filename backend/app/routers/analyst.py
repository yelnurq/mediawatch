"""ИИ-аналитик платформы — общеплатформенный помощник с RAG по всей базе.

В отличие от ``/ai/investigator`` (работает в контексте одного дела) и
``/copilot`` этот модуль отвечает на вопросы по ВСЕЙ платформе: собирает
сводку (кол-во дел, критических, сети, топ-категории), топ-кейсы по риску и,
если в сообщении встречается значение сущности (кошелёк / @канал / домен /
телефон / e-mail), находит связанные дела и аккаунты через ``Entity`` +
``CaseEntity`` + ``Video``.

Любая ошибка деградирует в graceful JSON c HTTP 200 и полем ``mode``
(``real`` при наличии ключа OpenAI, иначе ``fallback``). Весь UI — на русском.

Эндпоинты (интегратор монтирует под ``/api``):
  * ``POST /ai/analyst``              {message} -> {reply, citations, mode}
  * ``GET  /ai/analyst/suggestions``           -> {suggestions: [str]}
"""
from __future__ import annotations

import logging
import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, Campaign, Case, CaseEntity, Entity, Video
from app.providers import openai_llm

logger = logging.getLogger("amw.analyst")

router = APIRouter(tags=["ai-analyst"])


ANALYST_SYSTEM_RU = (
    "Ты — старший аналитик финансовой разведки на платформе AI Media Watch. "
    "Отвечай ТОЛЬКО на основании предоставленных данных платформы, не выдумывай "
    "факты, цифры и дела. Если данных недостаточно — честно сообщи об этом. "
    "Пиши кратко, по-деловому, на русском языке. Всегда ссылайся на конкретные "
    "дела по их идентификаторам (например, CASE-2026-0001), когда они есть в "
    "контексте. Не давай юридических гарантий, формулируй выводы как оценку риска."
)

SUGGESTIONS = [
    "Сколько активных дел и сколько из них критических?",
    "Какие сейчас топ-категории угроз на платформе?",
    "Покажи дела с самым высоким риском.",
    "Найди дела, связанные с кошельком TQn9Y2khEsLJW1ChVWFMSMeRDow5Kcbk1c",
    "С какими делами связан канал @invest_profit_kz?",
    "Какие сети мошенников наиболее активны?",
    "Сводка по платформе за последнее время.",
]


# ---------------------------------------------------------------------------
# Request schema (local — общий app/schemas.py не редактируем).
# ---------------------------------------------------------------------------
class AnalystRequest(BaseModel):
    message: str = ""


# ---------------------------------------------------------------------------
# Извлечение значения сущности из свободного текста запроса аналитика.
# ---------------------------------------------------------------------------
# Каждый паттерн -> (regex, тип сущности для подсказки пользователю).
_ENTITY_PATTERNS: list[tuple[re.Pattern, str]] = [
    # @канал / username (telegram и т.п.)
    (re.compile(r"@[A-Za-z0-9_]{3,}"), "канал"),
    # e-mail
    (re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), "e-mail"),
    # домен / сайт
    (re.compile(r"\b(?:https?://)?(?:www\.)?[A-Za-z0-9\-]+\.[A-Za-z]{2,}(?:/[^\s]*)?"), "домен"),
    # криптокошелёк (TRON/BTC/ETH-подобные длинные base58/hex строки)
    (re.compile(r"\b(?:0x[a-fA-F0-9]{40}|[A-Za-z0-9]{26,64})\b"), "кошелёк"),
    # телефон
    (re.compile(r"\+?\d[\d\s\-()]{7,}\d"), "телефон"),
]


def _extract_entity_candidates(message: str) -> list[str]:
    """Вернуть возможные значения сущностей из текста (порядок — по приоритету)."""
    found: list[str] = []
    seen: set[str] = set()
    for pattern, _hint in _ENTITY_PATTERNS:
        for m in pattern.findall(message or ""):
            val = (m or "").strip().strip(".,;:!?\"'()")
            # e-mail внутри домен-паттерна не дублируем
            if not val or len(val) < 4:
                continue
            key = val.lower()
            if key in seen:
                continue
            seen.add(key)
            found.append(val)
    return found


def _norm(s: str) -> str:
    return (s or "").strip().lower().lstrip("@")


# ---------------------------------------------------------------------------
# Сбор контекста платформы (RAG).
# ---------------------------------------------------------------------------
def _platform_stats(db: Session) -> dict:
    total_cases = db.query(Case).count()
    critical = db.query(Case).filter(Case.severity == "critical").count()
    high = db.query(Case).filter(Case.severity == "high").count()
    open_cases = db.query(Case).filter(Case.status == "open").count()
    networks = db.query(Campaign).count()
    accounts = db.query(Account).count()

    # Топ-категории по числу дел.
    cat_rows = (
        db.query(Case.category, Case.id)
        .all()
    )
    cat_counts: dict[str, int] = {}
    for category, _cid in cat_rows:
        cat_counts[category or "не определено"] = cat_counts.get(category or "не определено", 0) + 1
    top_categories = sorted(cat_counts.items(), key=lambda kv: kv[1], reverse=True)[:5]

    # Топ-сети по риску.
    top_networks = (
        db.query(Campaign).order_by(Campaign.risk.desc()).limit(5).all()
    )

    return {
        "total_cases": total_cases,
        "critical": critical,
        "high": high,
        "open_cases": open_cases,
        "networks": networks,
        "accounts": accounts,
        "top_categories": top_categories,
        "top_networks": top_networks,
    }


def _top_cases(db: Session, limit: int = 8) -> list[Case]:
    return db.query(Case).order_by(Case.risk_score.desc()).limit(limit).all()


def _find_by_entity(db: Session, candidates: list[str]) -> dict | None:
    """Найти сущность по любому из кандидатов и связанные дела/аккаунты."""
    if not candidates:
        return None

    entity: Entity | None = None
    matched_value = ""
    for cand in candidates:
        norm = _norm(cand)
        # точное совпадение (без учёта регистра/@)
        rows = db.query(Entity).filter(Entity.value.ilike(cand)).all()
        if not rows:
            rows = db.query(Entity).filter(Entity.value.ilike(f"%{norm}%")).all()
        # фильтруем по нормализованному совпадению, чтобы не цеплять мусор
        for r in rows:
            if _norm(r.value) == norm or norm in _norm(r.value):
                entity = r
                matched_value = cand
                break
        if entity:
            break

    if entity is None:
        return None

    # Дела, в которых встречается сущность.
    case_rows = (
        db.query(Case)
        .join(CaseEntity, CaseEntity.case_id == Case.id)
        .filter(CaseEntity.entity_id == entity.id)
        .order_by(Case.risk_score.desc())
        .all()
    )

    # Аккаунты, стоящие за этими делами (через видео).
    accounts: dict[str, Account] = {}
    for c in case_rows:
        video = db.get(Video, c.video_id) if c.video_id else None
        if video and video.account_id:
            acc = db.get(Account, video.account_id)
            if acc and acc.id not in accounts:
                accounts[acc.id] = acc

    return {
        "entity": entity,
        "matched_value": matched_value,
        "cases": case_rows,
        "accounts": list(accounts.values()),
    }


# ---------------------------------------------------------------------------
# Построение русского контекста для LLM.
# ---------------------------------------------------------------------------
def _stats_to_context(stats: dict) -> str:
    cats = ", ".join(f"{name} — {cnt}" for name, cnt in stats["top_categories"]) or "нет данных"
    nets = (
        "; ".join(
            f"{c.name} ({c.category}, риск {c.risk}, охват {c.estimated_reach})"
            for c in stats["top_networks"]
        )
        or "сетей не зафиксировано"
    )
    return (
        f"СВОДКА ПЛАТФОРМЫ:\n"
        f"- всего дел: {stats['total_cases']} (открытых: {stats['open_cases']})\n"
        f"- критических: {stats['critical']}, высокого риска: {stats['high']}\n"
        f"- отслеживаемых сетей: {stats['networks']}, аккаунтов: {stats['accounts']}\n"
        f"- топ-категории угроз: {cats}\n"
        f"- топ-сети по риску: {nets}\n"
    )


def _cases_to_context(cases: list[Case]) -> str:
    if not cases:
        return "ТОП-ДЕЛА: нет данных.\n"
    lines = [
        f"- {c.id}: риск {c.risk_score}, {c.category}, {c.severity}, статус {c.status}. "
        f"{(c.summary or '')[:160]}"
        for c in cases
    ]
    return "ТОП-ДЕЛА ПО РИСКУ:\n" + "\n".join(lines) + "\n"


def _entity_to_context(hit: dict) -> str:
    ent: Entity = hit["entity"]
    parts = [
        f"НАЙДЕННАЯ СУЩНОСТЬ: тип {ent.type}, значение {ent.value}, риск {ent.risk}."
    ]
    if hit["cases"]:
        parts.append("Связанные дела:")
        for c in hit["cases"]:
            parts.append(
                f"- {c.id}: риск {c.risk_score}, {c.category}, {c.severity}. "
                f"{(c.summary or '')[:140]}"
            )
    else:
        parts.append("Связанных дел не найдено.")
    if hit["accounts"]:
        parts.append("Связанные аккаунты:")
        for a in hit["accounts"]:
            parts.append(
                f"- @{a.username} ({a.platform}, подписчиков {a.followers}, "
                f"средний риск {a.avg_risk})"
            )
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------------------
# Цитаты.
# ---------------------------------------------------------------------------
def _citations(top_cases: list[Case], hit: dict | None) -> list[dict]:
    cites: list[dict] = []
    seen: set[str] = set()

    if hit:
        ent: Entity = hit["entity"]
        cites.append({"label": f"{ent.type}: {ent.value}", "ref": f"/entities/{ent.id}"})
        for c in hit["cases"]:
            if c.id not in seen:
                cites.append({"label": c.id, "ref": f"/cases/{c.id}"})
                seen.add(c.id)
    else:
        for c in top_cases[:5]:
            if c.id not in seen:
                cites.append({"label": c.id, "ref": f"/cases/{c.id}"})
                seen.add(c.id)
    return cites


# ---------------------------------------------------------------------------
# Детерминированный русский fallback (без ключа OpenAI).
# ---------------------------------------------------------------------------
def _fallback_reply(stats: dict, top_cases: list[Case], hit: dict | None) -> str:
    if hit:
        ent: Entity = hit["entity"]
        lines = [
            f"По значению «{ent.value}» (тип: {ent.type}, риск {ent.risk}) найдено "
            f"{len(hit['cases'])} связанных дел."
        ]
        if hit["cases"]:
            lines.append("Связанные дела:")
            for c in hit["cases"]:
                lines.append(
                    f"• {c.id} — риск {c.risk_score}, {c.category}, {c.severity}."
                )
        else:
            lines.append("Связанных дел в базе пока нет.")
        if hit["accounts"]:
            lines.append("Связанные аккаунты:")
            for a in hit["accounts"]:
                lines.append(
                    f"• @{a.username} ({a.platform}, подписчиков {a.followers}, "
                    f"средний риск {a.avg_risk})."
                )
        lines.append(
            "Рекомендация: проверьте сущность по спискам наблюдения и отследите "
            "её повторное использование в других делах."
        )
        return "\n".join(lines)

    # Общая сводка по платформе.
    cats = ", ".join(f"{name} ({cnt})" for name, cnt in stats["top_categories"]) or "нет данных"
    nets = (
        "; ".join(f"{c.name} (риск {c.risk})" for c in stats["top_networks"])
        or "сетей не зафиксировано"
    )
    lines = [
        f"Сводка по платформе: всего {stats['total_cases']} дел, из них "
        f"{stats['critical']} критических и {stats['high']} высокого риска; "
        f"открытых дел — {stats['open_cases']}.",
        f"Отслеживается сетей: {stats['networks']}, аккаунтов: {stats['accounts']}.",
        f"Топ-категории угроз: {cats}.",
        f"Наиболее рискованные сети: {nets}.",
    ]
    if top_cases:
        lines.append("Дела с наибольшим риском:")
        for c in top_cases[:5]:
            lines.append(f"• {c.id} — риск {c.risk_score}, {c.category}, {c.severity}.")
    lines.append(
        "Уточните вопрос: укажите кошелёк, @канал, домен или телефон — и я найду "
        "связанные дела и аккаунты."
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# POST /ai/analyst
# ---------------------------------------------------------------------------
@router.post("/ai/analyst")
def analyst(req: AnalystRequest, db: Session = Depends(get_db)):
    try:
        message = (req.message or "").strip()
        stats = _platform_stats(db)
        top_cases = _top_cases(db)

        candidates = _extract_entity_candidates(message)
        hit = _find_by_entity(db, candidates) if candidates else None

        citations = _citations(top_cases, hit)

        # Контекст для LLM.
        context_parts = [_stats_to_context(stats), _cases_to_context(top_cases)]
        if hit:
            context_parts.append(_entity_to_context(hit))
        context = "\n".join(context_parts)

        user_ru = (
            f"Вопрос аналитика: {message or 'Дай сводку по платформе.'}\n\n"
            f"ДАННЫЕ ПЛАТФОРМЫ:\n{context}"
        )

        res = openai_llm.chat(ANALYST_SYSTEM_RU, user_ru)
        text = (res.get("text") or "").strip()
        if res.get("mode") == "real" and text:
            return {"reply": text, "citations": citations, "mode": "real"}

        reply = _fallback_reply(stats, top_cases, hit)
        return {"reply": reply, "citations": citations, "mode": "fallback"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("analyst failed: %s", exc)
        return {
            "reply": (
                "Произошла внутренняя ошибка при формировании ответа. "
                "Повторите запрос позже."
            ),
            "citations": [],
            "mode": "fallback",
        }


# ---------------------------------------------------------------------------
# GET /ai/analyst/suggestions
# ---------------------------------------------------------------------------
@router.get("/ai/analyst/suggestions")
def analyst_suggestions():
    return {"suggestions": SUGGESTIONS}

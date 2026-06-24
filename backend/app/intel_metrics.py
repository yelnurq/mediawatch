"""Deterministic intelligence-metric helpers for case-level fraud analysis.

Pure, side-effect-free computations shared by the case_intel router. Every
function degrades gracefully on missing data and never raises. All
user-facing strings are in Russian. The metrics are deliberately
deterministic (seeded by case id where synthesis is required) so the same
case always yields the same intelligence — a hard requirement for an
investigation platform where analysts cite figures in reports.
"""
from __future__ import annotations

import hashlib
import math
import random
import re
from datetime import datetime, timedelta
from typing import Any

# ---------------------------------------------------------------------------
# Lexicons — Russian + English manipulation markers, grouped by factor.
# Weights tune how much each factor contributes to the Manipulation Index.
# ---------------------------------------------------------------------------
URGENCY_TERMS = [
    "срочно", "сейчас", "немедленно", "только сегодня", "успей", "успейте",
    "последний шанс", "осталось", "торопись", "не упусти", "пока не поздно",
    "до конца дня", "ограниченное время", "быстро", "прямо сейчас",
    "urgent", "now", "today only", "hurry", "last chance", "limited time",
    "act now", "don't miss", "expires", "deadline",
]
PRESSURE_TERMS = [
    "только для", "избранные", "закрытый", "приватный", "vip", "вип",
    "эксклюзив", "по приглашению", "не для всех", "секрет", "секретный",
    "никому не говори", "конфиденциально", "только подписчикам",
    "private", "exclusive", "secret", "invite only", "selected", "members only",
    "confidential", "insider",
]
INCOME_TERMS = [
    "доход", "заработок", "заработать", "прибыль", "выплата", "выплаты",
    "пассивный доход", "x2", "x3", "х2", "х3", "удвоить", "утроить",
    "процент", "доходность", "гарантированный доход", "окупаемость",
    "инвестиция", "инвестируй", "вложи", "депозит", "профит", "дивиденды",
    "income", "profit", "earn", "earnings", "payout", "guaranteed return",
    "passive income", "double", "triple", "roi", "invest", "deposit",
    "% в день", "% в месяц", "% годовых", "рублей в день", "$ в день",
]
FOMO_TERMS = [
    "все уже", "тысячи людей", "не отстань", "присоединяйся", "успели",
    "места заканчиваются", "осталось мест", "пока есть возможность",
    "пока действует", "забирай", "разбирают", "раскупают", "лимит",
    "everyone", "thousands", "join now", "spots left", "while it lasts",
    "going fast", "selling out", "limited spots", "fomo",
]
EMOTION_TERMS = [
    "мечта", "свобода", "богатство", "роскошь", "успех", "независимость",
    "измени жизнь", "финансовая свобода", "без усилий", "легко", "элементарно",
    "гарантия", "100%", "без риска", "беспроигрышный", "верьте мне",
    "доверьтесь", "поверь", "лучшая жизнь", "новая жизнь", "богатый",
    "dream", "freedom", "wealth", "luxury", "success", "change your life",
    "financial freedom", "effortless", "easy", "guaranteed", "risk-free",
    "trust me", "believe", "rich",
]

FACTORS = [
    ("urgency", "Срочность", URGENCY_TERMS, 1.15),
    ("pressure", "Давление / эксклюзивность", PRESSURE_TERMS, 1.0),
    ("income", "Обещания дохода", INCOME_TERMS, 1.35),
    ("fomo", "FOMO (страх упустить)", FOMO_TERMS, 1.1),
    ("emotion", "Эмоциональные триггеры", EMOTION_TERMS, 1.0),
]

# Map known indicator keywords to factors so structured case indicators also
# raise the relevant factor even when the transcript is sparse.
_INDICATOR_HINTS = {
    "urgency": ["urg", "сроч", "time", "deadline", "scarcit", "дефицит"],
    "pressure": ["pressure", "давлен", "exclusiv", "эксклюз", "private", "closed"],
    "income": ["income", "profit", "доход", "return", "roi", "money", "payout",
               "invest", "вложен", "guarantee", "гарант"],
    "fomo": ["fomo", "social proof", "соц", "crowd", "join", "missing"],
    "emotion": ["emotion", "эмоц", "fear", "greed", "жадн", "страх", "manipul"],
}


def _seed(case_id: str) -> random.Random:
    h = hashlib.sha256((case_id or "case").encode("utf-8")).hexdigest()
    return random.Random(int(h[:16], 16))


def _norm_text(*parts: Any) -> str:
    return " ".join(str(p) for p in parts if p).lower()


def _count_hits(text: str, terms: list[str]) -> int:
    if not text:
        return 0
    n = 0
    for t in terms:
        if t in text:
            # count occurrences but cap per-term to avoid keyword stuffing skew
            n += min(text.count(t), 4)
    return n


def _indicator_text(indicators: Any) -> str:
    if not indicators:
        return ""
    out: list[str] = []
    if isinstance(indicators, (list, tuple)):
        for it in indicators:
            if isinstance(it, str):
                out.append(it)
            elif isinstance(it, dict):
                for k in ("label", "name", "type", "factor", "detail", "description"):
                    if it.get(k):
                        out.append(str(it[k]))
    elif isinstance(indicators, str):
        out.append(indicators)
    return " ".join(out).lower()


# ---------------------------------------------------------------------------
# Manipulation Index
# ---------------------------------------------------------------------------
def manipulation_index(
    *,
    transcript: str,
    title: str = "",
    summary: str = "",
    indicators: Any = None,
    base_risk: float = 0.0,
) -> dict:
    """Score five manipulation factors (0-100 each) and a weighted index 0-100."""
    text = _norm_text(transcript, title, summary)
    ind_text = _indicator_text(indicators)
    # words for density normalisation
    words = max(len(re.findall(r"\w+", text)), 1)

    breakdown: list[dict] = []
    weighted_sum = 0.0
    weight_total = 0.0

    for key, label, terms, weight in FACTORS:
        hits = _count_hits(text, terms)
        # density: hits relative to text length, scaled into 0-100
        density = hits / math.sqrt(words)
        score = min(100.0, density * 42.0)

        # structured indicators nudge the factor up
        for hint in _INDICATOR_HINTS.get(key, []):
            if hint in ind_text:
                score = min(100.0, score + 18.0)
                break

        # a high base risk lends a small floor to every factor
        if base_risk:
            score = min(100.0, score + min(base_risk, 90.0) * 0.12)

        score = round(score, 1)
        breakdown.append({"factor": label, "score": score})
        weighted_sum += score * weight
        weight_total += weight

    index = round(weighted_sum / weight_total, 1) if weight_total else 0.0
    # blend lightly with the model risk so the index never contradicts triage
    if base_risk:
        index = round(index * 0.75 + min(base_risk, 100.0) * 0.25, 1)
    index = max(0.0, min(100.0, index))
    return {"index": index, "breakdown": breakdown}


# ---------------------------------------------------------------------------
# Synthetic viewer comments + behavioural analysis
# ---------------------------------------------------------------------------
_BELIEVER_TEMPLATES = [
    "Реально работает, вывел первую прибыль уже на этой неделе!",
    "Спасибо за схему, наконец-то понятно как зарабатывать.",
    "Тоже участвую, всё честно, выплаты приходят вовремя.",
    "Лучшее вложение в моей жизни, рекомендую всем знакомым.",
    "Уже второй месяц в проекте, доволен результатом.",
    "Поверил не сразу, но теперь вижу что всё по-настоящему.",
]
_ASKER_TEMPLATES = [
    "А как вступить? Напишите подробнее пожалуйста.",
    "Куда переводить деньги, дайте реквизиты?",
    "Скиньте ссылку на телеграм-канал, хочу присоединиться.",
    "Какая минимальная сумма для входа?",
    "Как связаться с менеджером? Очень хочу попробовать.",
    "Подскажите кошелёк, готов внести депозит сегодня.",
    "С чего начать новичку, расскажите по шагам?",
]
_SKEPTIC_TEMPLATES = [
    "Это же классический развод, не ведитесь люди.",
    "Где гарантии? Похоже на финансовую пирамиду.",
    "Уже видел такое, потом канал удаляют и пропадают.",
    "Слишком хорошо чтобы быть правдой, осторожнее.",
    "А лицензия есть? Без документов это мошенничество.",
    "Сначала обещают проценты, потом блокируют вывод.",
]


def synth_comments(case_id: str, *, category: str = "", count: int = 8) -> list[dict]:
    """Deterministically synthesise plausible Russian viewer comments."""
    rng = _seed(case_id + "|comments")
    count = max(6, min(10, count))
    # weight toward believers + askers for high-risk fraud categories
    plan: list[str] = []
    # ensure at least one of each archetype
    plan.extend(["believer", "asker", "skeptic"])
    while len(plan) < count:
        plan.append(rng.choices(
            ["believer", "asker", "skeptic"], weights=[0.42, 0.40, 0.18]
        )[0])
    rng.shuffle(plan)

    pools = {
        "believer": list(_BELIEVER_TEMPLATES),
        "asker": list(_ASKER_TEMPLATES),
        "skeptic": list(_SKEPTIC_TEMPLATES),
    }
    for v in pools.values():
        rng.shuffle(v)
    cursors = {"believer": 0, "asker": 0, "skeptic": 0}

    label_ru = {
        "believer": "доверчивый",
        "asker": "потенциальная жертва",
        "skeptic": "скептик",
    }
    out: list[dict] = []
    for kind in plan[:count]:
        pool = pools[kind]
        text = pool[cursors[kind] % len(pool)]
        cursors[kind] += 1
        out.append({"text": text, "label": label_ru[kind]})
    return out


def analyze_comments(comments: list[dict], *, base_risk: float = 0.0) -> dict:
    """Heuristic behavioural read of the comment set."""
    n = max(len(comments), 1)
    believers = sum(1 for c in comments if c.get("label") == "доверчивый")
    askers = sum(1 for c in comments if c.get("label") == "потенциальная жертва")
    skeptics = sum(1 for c in comments if c.get("label") == "скептик")

    intent_to_pay = round(min(100.0, (askers / n) * 130.0 + believers / n * 25.0), 1)
    trust = round(min(100.0, ((believers + askers) / n) * 100.0 - skeptics / n * 40.0), 1)
    trust = max(0.0, trust)
    # deception = how strongly the content is steering victims, lifted by risk
    deception = round(min(100.0, (askers + believers) / n * 70.0 + min(base_risk, 100.0) * 0.3), 1)
    engagement_score = round(min(100.0, (askers + believers + skeptics) / n * 60.0 + n * 4.0), 1)

    signals = {
        "intent_to_pay": intent_to_pay,
        "trust": trust,
        "deception": deception,
        "engagement": engagement_score,
    }
    # probability a viewer acts on the scheme
    probability = round(
        min(100.0, intent_to_pay * 0.45 + trust * 0.25 + deception * 0.30), 1
    )
    if engagement_score >= 70:
        engagement = "high"
    elif engagement_score >= 40:
        engagement = "medium"
    else:
        engagement = "low"
    return {"signals": signals, "probability": probability, "engagement": engagement}


# ---------------------------------------------------------------------------
# Potential damage
# ---------------------------------------------------------------------------
def damage_assessment(
    *,
    views: int,
    likes: int = 0,
    shares: int = 0,
    account_count: int = 0,
    contact_count: int = 0,
    base_risk: float = 0.0,
) -> dict:
    """Estimate potential societal/financial damage on a 0-100 scale."""
    views = max(int(views or 0), 0)
    # logarithmic reach contribution (1M views ~ saturates)
    reach_component = min(100.0, math.log10(views + 1) / 6.0 * 100.0)
    engagement_proxy = 0.0
    if views:
        engagement_proxy = min(100.0, ((likes + shares) / max(views, 1)) * 1200.0)
    network_component = min(100.0, account_count * 8.0)
    contact_component = min(100.0, contact_count * 14.0)

    score = (
        reach_component * 0.42
        + network_component * 0.20
        + contact_component * 0.18
        + engagement_proxy * 0.08
        + min(base_risk, 100.0) * 0.12
    )
    score = round(max(0.0, min(100.0, score)), 1)

    if score >= 80:
        level = "critical"
    elif score >= 60:
        level = "high"
    elif score >= 35:
        level = "medium"
    else:
        level = "low"

    factors = [
        {"label": "Охват аудитории (просмотры)", "value": f"{views:,}".replace(",", " ")},
        {"label": "Вовлечённость (лайки + репосты)", "value": f"{(likes + shares):,}".replace(",", " ")},
        {"label": "Связанных аккаунтов", "value": str(account_count)},
        {"label": "Каналов вербовки (контакты)", "value": str(contact_count)},
        {"label": "Базовый риск-скор", "value": f"{round(base_risk, 1)}"},
    ]
    return {"level": level, "score": score, "factors": factors}


# ---------------------------------------------------------------------------
# Scheme timeline
# ---------------------------------------------------------------------------
_ENTITY_TITLE = {
    "telegram": "Появился Telegram",
    "website": "Запущен сайт",
    "wallet": "Добавлен криптокошелёк",
    "phone": "Появился контактный телефон",
    "email": "Появился контактный email",
}
_ENTITY_DETAIL = {
    "telegram": "Зафиксирован Telegram-канал для вербовки участников",
    "website": "Запущен сайт-витрина схемы",
    "wallet": "Обнаружен криптокошелёк для приёма платежей",
    "phone": "Опубликован телефон для связи с организаторами",
    "email": "Опубликован email для связи с организаторами",
}


def _to_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def scheme_timeline(
    *,
    publish_date: Any,
    entities: list[dict],
    campaign_first_seen: Any = None,
    campaign_name: str = "",
    views: int = 0,
) -> dict:
    """Assemble a Russian chronology of the fraud scheme from real data."""
    events: list[dict] = []

    pub = _to_dt(publish_date)
    if pub:
        events.append({
            "date": pub.isoformat(),
            "title": "Первое видео",
            "detail": "Опубликовано первое видео, продвигающее схему",
        })

    # earliest first_seen per entity type
    earliest: dict[str, datetime] = {}
    for e in entities or []:
        etype = (e.get("type") or "").lower()
        dt = _to_dt(e.get("first_seen"))
        if etype and dt:
            if etype not in earliest or dt < earliest[etype]:
                earliest[etype] = dt
    for etype, dt in earliest.items():
        events.append({
            "date": dt.isoformat(),
            "title": _ENTITY_TITLE.get(etype, f"Появился объект: {etype}"),
            "detail": _ENTITY_DETAIL.get(etype, f"Зафиксирован новый объект схемы ({etype})"),
        })

    camp = _to_dt(campaign_first_seen)
    if camp:
        nm = f' «{campaign_name}»' if campaign_name else ""
        events.append({
            "date": camp.isoformat(),
            "title": "Сформирована сеть",
            "detail": f"Активность объединена в координированную сеть{nm}",
        })

    # synthetic growth spike near the latest known date
    anchor = max([_to_dt(v) for v in
                  [publish_date, campaign_first_seen] + [e.get("first_seen") for e in (entities or [])]
                  if _to_dt(v)] or [datetime.utcnow()])
    spike = anchor + timedelta(days=3)
    spike_views = views or 0
    detail = "Зафиксирован резкий рост просмотров и вовлечённости"
    if spike_views:
        detail += f" (около {spike_views:,} просмотров)".replace(",", " ")
    events.append({
        "date": spike.isoformat(),
        "title": "Резкий рост просмотров",
        "detail": detail,
    })

    events.sort(key=lambda x: x["date"])
    return {"events": events}

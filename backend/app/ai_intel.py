"""AI Intelligence core — evidence gathering, Russian prompts, deterministic
fallbacks for the AI investigator, executive summaries and reach forecasting.

Everything user-facing is in RUSSIAN. The module never raises to the request
path: each public helper degrades to a grounded, deterministic Russian answer
computed strictly from the case data when no LLM key is configured.

The platform's only LLM provider is :mod:`app.providers.openai_llm`
(``chat(system_ru, user_ru) -> {text, mode}``). When ``mode != "real"`` we
return a rich deterministic Russian response built from the evidence — never a
fabrication beyond the stored data.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.models import Campaign, Case, CaseEntity, Entity, Video


# ---------------------------------------------------------------------------
# Russian label maps (data is stored with English category/severity codes).
# ---------------------------------------------------------------------------
_CATEGORY_RU = {
    "investment_fraud": "инвестиционное мошенничество",
    "investment": "инвестиционное мошенничество",
    "gambling": "нелегальный гемблинг",
    "illegal_gambling": "нелегальный гемблинг",
    "ponzi": "финансовая пирамида",
    "pyramid": "финансовая пирамида",
    "crypto_scam": "криптомошенничество",
    "crypto": "криптомошенничество",
    "phishing": "фишинг",
    "fake_giveaway": "фейковый розыгрыш",
    "loan_scam": "кредитное мошенничество",
    "deepfake": "дипфейк / подделка личности",
    "misinformation": "дезинформация",
    "other": "иная мошенническая схема",
}

_SEVERITY_RU = {
    "critical": "критическая",
    "high": "высокая",
    "medium": "средняя",
    "low": "низкая",
}

_ENTITY_TYPE_RU = {
    "telegram": "Telegram-канал",
    "website": "веб-сайт",
    "wallet": "криптокошелёк",
    "phone": "телефон",
    "email": "email",
    "card": "банковская карта",
    "domain": "домен",
}

_CHANNEL_RU = {
    "speech": "речь / аудио",
    "ocr": "текст на экране (OCR)",
    "visual": "визуальные признаки",
    "metadata": "метаданные",
    "network": "сетевые связи",
}


def category_ru(code: str | None) -> str:
    if not code:
        return "не классифицировано"
    return _CATEGORY_RU.get(str(code).lower(), str(code))


def severity_ru(code: str | None) -> str:
    if not code:
        return "не определена"
    return _SEVERITY_RU.get(str(code).lower(), str(code))


# ---------------------------------------------------------------------------
# Evidence gathering
# ---------------------------------------------------------------------------
def gather_evidence(db: Session, case_id: str) -> dict | None:
    """Collect every grounded fact about a case into a single dict.

    Returns ``None`` if the case does not exist.
    """
    case = db.get(Case, case_id) if case_id else None
    if case is None:
        return None

    video = db.get(Video, case.video_id) if case.video_id else None
    campaign = (
        db.get(Campaign, video.campaign_id)
        if video and video.campaign_id
        else None
    )

    ent_rows = (
        db.query(Entity)
        .join(CaseEntity, CaseEntity.entity_id == Entity.id)
        .filter(CaseEntity.case_id == case.id)
        .all()
    )
    entities = [
        {
            "id": e.id,
            "type": e.type,
            "type_ru": _ENTITY_TYPE_RU.get(str(e.type).lower(), str(e.type)),
            "value": e.value,
            "risk": round(float(e.risk or 0.0), 1),
            "notes": e.notes or "",
        }
        for e in ent_rows
    ]

    breakdown = {
        "speech": round(float(case.risk_speech or 0.0), 1),
        "ocr": round(float(case.risk_ocr or 0.0), 1),
        "visual": round(float(case.risk_visual or 0.0), 1),
        "metadata": round(float(case.risk_metadata or 0.0), 1),
        "network": round(float(case.risk_network or 0.0), 1),
    }

    transcript = ""
    if video and video.transcript:
        transcript = video.transcript.strip()

    return {
        "case_id": case.id,
        "category": case.category,
        "category_ru": category_ru(case.category),
        "severity": case.severity,
        "severity_ru": severity_ru(case.severity),
        "status": case.status,
        "priority": case.priority,
        "risk_score": round(float(case.risk_score or 0.0), 1),
        "confidence": round(float(case.confidence or 0.0), 1),
        "summary": case.summary or "",
        "verdict": case.verdict or "",
        "breakdown": breakdown,
        "risk_factors": list(case.risk_factors or []),
        "indicators": list(case.indicators or []),
        "recommendations": list(case.recommendations or []),
        "entities": entities,
        "transcript": transcript,
        "video": {
            "id": video.id if video else None,
            "title": video.title if video else "",
            "platform": video.platform if video else "",
            "views": int(video.views or 0) if video else 0,
            "likes": int(video.likes or 0) if video else 0,
            "shares": int(video.shares or 0) if video else 0,
            "publish_date": video.publish_date if video else None,
            "language": video.language if video else "",
        },
        "campaign": (
            {
                "id": campaign.id,
                "name": campaign.name,
                "category_ru": category_ru(campaign.category),
                "risk": round(float(campaign.risk or 0.0), 1),
                "reach": int(campaign.estimated_reach or 0),
                "explanation": campaign.explanation or "",
            }
            if campaign
            else None
        ),
    }


# ---------------------------------------------------------------------------
# Evidence -> Russian text block for the LLM (grounding context)
# ---------------------------------------------------------------------------
def evidence_to_ru_context(ev: dict) -> str:
    lines: list[str] = []
    lines.append(f"ИДЕНТИФИКАТОР ДЕЛА: {ev['case_id']}")
    lines.append(f"КАТЕГОРИЯ СХЕМЫ: {ev['category_ru']}")
    lines.append(
        f"УРОВЕНЬ РИСКА: {ev['risk_score']}/100 "
        f"(достоверность {ev['confidence']}%, серьёзность — {ev['severity_ru']})"
    )
    lines.append(f"СТАТУС РАССЛЕДОВАНИЯ: {ev['status']} / приоритет {ev['priority']}")
    if ev["summary"]:
        lines.append(f"КРАТКОЕ ОПИСАНИЕ: {ev['summary']}")
    if ev["verdict"]:
        lines.append(f"ВЕРДИКТ АНАЛИЗА: {ev['verdict']}")

    b = ev["breakdown"]
    lines.append(
        "РАЗБИВКА РИСКА ПО КАНАЛАМ: "
        + ", ".join(f"{_CHANNEL_RU[k]} — {b[k]}" for k in b)
    )

    if ev["risk_factors"]:
        lines.append(
            "ФАКТОРЫ РИСКА: " + "; ".join(str(x) for x in ev["risk_factors"][:12])
        )
    if ev["indicators"]:
        lines.append(
            "ИНДИКАТОРЫ: " + "; ".join(str(x) for x in ev["indicators"][:12])
        )

    if ev["entities"]:
        ent_str = "; ".join(
            f"{e['type_ru']}: {e['value']} (риск {e['risk']})" for e in ev["entities"]
        )
        lines.append(f"СВЯЗАННЫЕ ВНЕПЛАТФОРМЕННЫЕ СУЩНОСТИ ({len(ev['entities'])}): {ent_str}")
    else:
        lines.append("СВЯЗАННЫЕ СУЩНОСТИ: не зафиксированы.")

    vid = ev["video"]
    if vid["id"]:
        lines.append(
            f"МАТЕРИАЛ: «{vid['title']}» на платформе {vid['platform']}; "
            f"просмотры {vid['views']:,}, лайки {vid['likes']:,}, репосты {vid['shares']:,}."
        )

    if ev["campaign"]:
        c = ev["campaign"]
        lines.append(
            f"КАМПАНИЯ/СЕТЬ: «{c['name']}» ({c['category_ru']}, риск {c['risk']}, "
            f"охват {c['reach']:,}). {c['explanation']}"
        )

    if ev["recommendations"]:
        lines.append(
            "РЕКОМЕНДАЦИИ: " + "; ".join(str(r) for r in ev["recommendations"][:8])
        )

    if ev["transcript"]:
        tr = ev["transcript"]
        lines.append("ФРАГМЕНТ ТРАНСКРИПТА: " + (tr[:1500] + ("…" if len(tr) > 1500 else "")))

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Investigator persona — system prompt
# ---------------------------------------------------------------------------
INVESTIGATOR_SYSTEM_RU = (
    "Вы — старший аналитик по расследованию финансовых преступлений на платформе "
    "AI Media Watch. Объект анализа — МОШЕННИЧЕСКАЯ СХЕМА, а не отдельное видео. "
    "Отвечайте СТРОГО на основании предоставленных доказательств по делу: не "
    "придумывайте факты, не добавляйте сведений, которых нет в материалах. Если "
    "данных недостаточно — прямо укажите это. В каждом ответе ссылайтесь на "
    "идентификатор дела. Пишите профессионально, по-русски, чётко и по существу, "
    "как для оперативной справки следователя. Используйте маркированные списки, "
    "когда это уместно."
)


def investigator_fallback(ev: dict, message: str) -> str:
    """Deterministic, grounded Russian answer when no LLM key is available.

    Mirrors the routing style of the English copilot but entirely in Russian and
    driven by the gathered evidence.
    """
    msg = (message or "").lower().strip()
    cid = ev["case_id"]

    def _entities_block() -> str:
        if not ev["entities"]:
            return f"К делу {cid} в настоящий момент не привязано ни одной внеплатформенной сущности."
        listed = "\n".join(
            f"• {e['type_ru']}: {e['value']} (уровень риска {e['risk']})"
            for e in ev["entities"]
        )
        return (
            f"Дело {cid} ссылается на {len(ev['entities'])} внеплатформенных "
            f"сущностей, образующих воронку мошеннической схемы:\n{listed}\n"
            "Рекомендуется проверить их по спискам наблюдения и отследить повторное "
            "использование в других делах."
        )

    def _risk_block() -> str:
        b = ev["breakdown"]
        top = max(b, key=b.get)
        return (
            f"Итоговый риск по делу {cid} — {ev['risk_score']}/100 "
            f"(достоверность {ev['confidence']}%). Это взвешенная оценка по пяти каналам: "
            f"{_CHANNEL_RU['speech']} — {b['speech']}, {_CHANNEL_RU['ocr']} — {b['ocr']}, "
            f"{_CHANNEL_RU['visual']} — {b['visual']}, {_CHANNEL_RU['metadata']} — {b['metadata']}, "
            f"{_CHANNEL_RU['network']} — {b['network']}. Доминирующий драйвер — канал «{_CHANNEL_RU[top]}». "
            f"Классификация: {ev['category_ru']} (серьёзность — {ev['severity_ru']})."
        )

    def _campaign_block() -> str:
        if ev["campaign"]:
            c = ev["campaign"]
            return (
                f"Дело {cid} входит в координированную сеть «{c['name']}» "
                f"({c['category_ru']}, риск {c['risk']}, охват {c['reach']:,}). {c['explanation']}"
            )
        return (
            f"Дело {cid} пока не атрибутировано конкретной координированной кампании, "
            f"однако его шаблон соответствует операциям типа «{ev['category_ru']}». {ev['summary']}"
        )

    def _recs_block() -> str:
        if ev["recommendations"]:
            recs = "\n".join(f"• {r}" for r in ev["recommendations"])
            return f"Рекомендуемые действия по делу {cid}:\n{recs}"
        return (
            f"По делу {cid} формализованных рекомендаций пока нет. "
            "Базовые шаги: эскалация связанных сущностей, проверка по watchlist, "
            "фиксация доказательств и запрос на блокировку платёжных реквизитов."
        )

    def _why_block() -> str:
        parts = [f"Оценка по делу {cid}: {ev['verdict'] or ev['summary']}".strip()]
        if ev["risk_factors"]:
            parts.append(
                "Ключевые факторы риска: "
                + "; ".join(str(x) for x in ev["risk_factors"][:6])
                + "."
            )
        if ev["indicators"]:
            parts.append(
                "Зафиксированные индикаторы: "
                + "; ".join(str(x) for x in ev["indicators"][:6])
                + "."
            )
        return "\n\n".join(p for p in parts if p)

    if any(k in msg for k in ("сущност", "связ", "entit", "link", "кошел", "telegram", "сайт")):
        return _entities_block()
    if any(k in msg for k in ("риск", "оцен", "score", "балл", "почему высок")):
        return _risk_block()
    if any(k in msg for k in ("кампан", "сет", "network", "campaign", "координ")):
        return _campaign_block()
    if any(k in msg for k in ("рекоменд", "действ", "что делать", "next", "action", "шаг")):
        return _recs_block()
    if any(k in msg for k in ("почему", "подозр", "опасн", "why", "suspicious", "схем")):
        return _why_block()

    # Default: grounded overview + capabilities hint.
    return (
        f"По делу {cid} ({ev['category_ru']}, риск {ev['risk_score']}/100): "
        f"{ev['summary'] or ev['verdict']}\n\n"
        "Я могу объяснить оценку риска, перечислить связанные сущности, описать "
        "кампанию/сеть, к которой относится дело, или предложить дальнейшие действия. "
        "Каждый ответ основан только на материалах дела."
    )


def build_citations(ev: dict) -> list[dict]:
    cites: list[dict] = [{"label": ev["case_id"], "ref": f"/cases/{ev['case_id']}"}]
    if ev["campaign"]:
        cites.append(
            {"label": ev["campaign"]["name"], "ref": f"/campaigns/{ev['campaign']['id']}"}
        )
    for e in ev["entities"][:6]:
        cites.append({"label": e["value"], "ref": f"/entities/{e['id']}"})
    return cites


# ---------------------------------------------------------------------------
# Executive summary
# ---------------------------------------------------------------------------
EXEC_SUMMARY_SYSTEM_RU = (
    "Вы — руководитель аналитического отдела платформы AI Media Watch. Составьте "
    "краткое управленческое резюме (executive summary) по мошеннической схеме на "
    "русском языке. СТРОГО НЕ БОЛЕЕ 10 предложений. Структура с подзаголовками: "
    "«Краткое описание угрозы», «Ключевые риски», «Связанные сущности», "
    "«Рекомендации». Опирайтесь только на предоставленные доказательства, без "
    "вымысла. Тон — деловой, для топ-менеджмента."
)


def exec_summary_user_ru(ev: dict) -> str:
    return (
        "Составьте управленческое резюме по следующему делу. Доказательства:\n\n"
        + evidence_to_ru_context(ev)
    )


def exec_summary_fallback(ev: dict) -> str:
    cid = ev["case_id"]
    b = ev["breakdown"]
    top = max(b, key=b.get)

    threat = (
        ev["summary"]
        or ev["verdict"]
        or f"Дело {cid} классифицировано как «{ev['category_ru']}»."
    )
    # Trim threat to a single sentence-ish chunk to respect the budget.
    threat_short = threat.strip()
    if len(threat_short) > 320:
        threat_short = threat_short[:317].rsplit(" ", 1)[0] + "…"

    risks = (
        f"Итоговый риск — {ev['risk_score']}/100 (достоверность {ev['confidence']}%, "
        f"серьёзность — {ev['severity_ru']}); основной драйвер — канал «{_CHANNEL_RU[top]}»."
    )
    if ev["risk_factors"]:
        risks += " Факторы: " + "; ".join(str(x) for x in ev["risk_factors"][:4]) + "."

    if ev["entities"]:
        ent_short = "; ".join(
            f"{e['type_ru']} {e['value']}" for e in ev["entities"][:5]
        )
        entities = f"Зафиксировано {len(ev['entities'])} внеплатформенных сущностей: {ent_short}."
    else:
        entities = "Внеплатформенные сущности не зафиксированы."

    if ev["campaign"]:
        c = ev["campaign"]
        entities += f" Дело связано с сетью «{c['name']}» (охват {c['reach']:,})."

    if ev["recommendations"]:
        recs = "; ".join(str(r) for r in ev["recommendations"][:4]) + "."
    else:
        recs = (
            "Эскалировать связанные сущности, проверить их по спискам наблюдения, "
            "зафиксировать доказательства и инициировать блокировку платёжных реквизитов."
        )

    return (
        "Краткое описание угрозы:\n"
        f"{threat_short}\n\n"
        "Ключевые риски:\n"
        f"{risks}\n\n"
        "Связанные сущности:\n"
        f"{entities}\n\n"
        "Рекомендации:\n"
        f"{recs}"
    )


# ---------------------------------------------------------------------------
# Reach forecast — deterministic compounded/logistic growth model
# ---------------------------------------------------------------------------
def _days_since(publish_date) -> int:
    if not publish_date:
        return 1
    try:
        if isinstance(publish_date, str):
            publish_date = datetime.fromisoformat(publish_date)
        delta = (datetime.utcnow() - publish_date).days
        return max(1, int(delta))
    except Exception:  # noqa: BLE001
        return 1


def _engagement_rate(views: int, likes: int, shares: int) -> float:
    if views <= 0:
        return 0.0
    return min(1.0, (likes + 2.0 * shares) / float(views))


def forecast_model(ev: dict) -> dict:
    """Project reach over 7 and 30 days with a deterministic growth model.

    Daily growth is derived from observed engagement and the material's age:
    fresh, highly-engaging content compounds faster; older content saturates.
    A logistic carrying-capacity damps unrealistic exponential blow-up.
    """
    vid = ev["video"]
    current = max(0, int(vid["views"] or 0))
    days = _days_since(vid["publish_date"])
    eng = _engagement_rate(vid["views"], vid["likes"], vid["shares"])

    # Risk amplifies suspected coordinated boosting; engagement drives virality.
    risk_factor = ev["risk_score"] / 100.0
    base_daily = 0.015 + 0.18 * eng + 0.06 * risk_factor  # 1.5%–~25% / day

    # Age decay: older content grows slower (audience already saturated).
    age_decay = 1.0 / (1.0 + days / 14.0)
    daily_rate = base_daily * (0.35 + 0.65 * age_decay)
    daily_rate = max(0.005, min(0.30, daily_rate))

    # Logistic carrying capacity: a multiple of current reach + campaign reach.
    camp_reach = ev["campaign"]["reach"] if ev["campaign"] else 0
    capacity = max(current * 6.0, current + camp_reach * 1.5, current + 5000.0)

    def _project(horizon_days: int) -> int:
        v = float(max(current, 1))
        for _ in range(horizon_days):
            growth = daily_rate * v * (1.0 - v / capacity)
            v = min(capacity, v + max(0.0, growth))
        return int(round(v))

    reach_7d = _project(7)
    reach_30d = _project(30)
    # Guard monotonicity.
    reach_7d = max(reach_7d, current)
    reach_30d = max(reach_30d, reach_7d)

    return {
        "current_views": current,
        "reach_7d": reach_7d,
        "reach_30d": reach_30d,
        "daily_rate": round(daily_rate, 4),
        "engagement": round(eng, 4),
        "days_since_publish": days,
        "capacity": int(capacity),
    }


FORECAST_SYSTEM_RU = (
    "Вы — аналитик распространения контента платформы AI Media Watch. На основе "
    "предоставленной модели роста охвата составьте короткий прогноз на русском "
    "языке (3–5 предложений): динамика, факторы ускорения/насыщения, риск "
    "вирального распространения мошеннической схемы и приоритет реагирования. "
    "Используйте только переданные числа, без вымысла."
)


def forecast_user_ru(ev: dict, model: dict) -> str:
    return (
        f"Дело {ev['case_id']} — {ev['category_ru']}, риск {ev['risk_score']}/100.\n"
        f"Текущие просмотры: {model['current_views']:,}.\n"
        f"Дней с момента публикации: {model['days_since_publish']}.\n"
        f"Уровень вовлечённости: {model['engagement']}.\n"
        f"Суточный темп роста модели: {model['daily_rate']}.\n"
        f"Прогноз охвата через 7 дней: {model['reach_7d']:,}.\n"
        f"Прогноз охвата через 30 дней: {model['reach_30d']:,}.\n"
        "Дайте краткую аналитическую интерпретацию этих цифр."
    )


def forecast_fallback_narrative(ev: dict, model: dict) -> str:
    cur = model["current_views"]
    r7 = model["reach_7d"]
    r30 = model["reach_30d"]
    growth7 = ((r7 - cur) / cur * 100.0) if cur > 0 else 0.0
    growth30 = ((r30 - cur) / cur * 100.0) if cur > 0 else 0.0

    if model["daily_rate"] >= 0.15:
        tempo = "высокий темп распространения"
        priority = "Требуется срочное реагирование: высока вероятность вирального охвата."
    elif model["daily_rate"] >= 0.07:
        tempo = "умеренный, но устойчивый рост"
        priority = "Рекомендуется приоритетный мониторинг и подготовка к эскалации."
    else:
        tempo = "затухающую динамику (аудитория близка к насыщению)"
        priority = "Острый рост маловероятен; достаточно планового наблюдения."

    return (
        f"По делу {ev['case_id']} ({ev['category_ru']}) текущий охват составляет "
        f"{cur:,} просмотров. Модель прогнозирует {r7:,} просмотров через 7 дней "
        f"(+{growth7:.0f}%) и {r30:,} через 30 дней (+{growth30:.0f}%), что отражает "
        f"{tempo} при уровне вовлечённости {model['engagement']:.2f} и суточном темпе "
        f"{model['daily_rate']*100:.1f}%. {priority}"
    )

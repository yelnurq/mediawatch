"""Активное обучение, объяснимость и калибровка модели риска.

Самостоятельно префиксуется частично через пути эндпоинтов; интегратор
монтирует роутер под ``/api``. Все ответы на русском, additive-only.

Эндпоинты никогда не возвращают HTTP 500 для отсутствующей опциональной
зависимости / модели — деградируют мягко и отдают JSON c HTTP 200.

Эндпоинты:
    GET /learning/queue           -> очередь активного обучения (наименьшая уверенность)
    GET /cases/{case_id}/explain  -> объяснимость на уровне каналов/фраз/объектов
    GET /risk/calibration         -> качество модели по подтверждённым вердиктам
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db

logger = logging.getLogger("amw.routers.learning")

router = APIRouter(tags=["learning"])


# ---------------------------------------------------------------------------
# Названия каналов на русском
# ---------------------------------------------------------------------------
_CHANNEL_RU = {
    "speech": "Речь / транскрипт",
    "ocr": "Текст на экране (OCR)",
    "visual": "Визуальные признаки",
    "metadata": "Метаданные / поведение",
    "network": "Сетевые связи",
}

# Поля Case с per-channel вкладом риска (0-100).
_CHANNEL_FIELDS = {
    "speech": "risk_speech",
    "ocr": "risk_ocr",
    "visual": "risk_visual",
    "metadata": "risk_metadata",
    "network": "risk_network",
}

_POSITIVE_VERDICTS = {"confirmed", "escalated"}
_NEGATIVE_VERDICTS = {"dismissed"}
_REVIEWED_VERDICTS = _POSITIVE_VERDICTS | _NEGATIVE_VERDICTS


def _f(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _case_title(case, video=None) -> str:
    """Человекочитаемый заголовок кейса (по заголовку видео либо по категории)."""
    if video is not None:
        title = getattr(video, "title", "") or ""
        if title:
            return title
    cat = getattr(case, "category", "") or ""
    return f"Кейс {getattr(case, 'id', '')} — {cat}" if cat else f"Кейс {getattr(case, 'id', '')}"


# ---------------------------------------------------------------------------
# GET /learning/queue — очередь активного обучения
# ---------------------------------------------------------------------------
@router.get("/learning/queue")
def learning_queue(limit: int = 20, db: Session = Depends(get_db)):
    """Кейсы, по которым модель наименее уверена (наибольшая неопределённость).

    Если доступна ``app.ml.risk_model`` с предсказанием вероятности — считаем
    ``p`` из ``ml_score`` и ``uncertainty = 1 - 2*|p - 0.5|``. Иначе берём
    неопределённость по близости ``risk_score`` к 50:
    ``uncertainty = 1 - |risk - 50| / 50``.

    Возвращает топ по неопределённости среди непросмотренных кейсов.
    """
    try:
        limit = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        limit = 20

    try:
        from app.models import Case, Video  # lazy

        cases = (
            db.query(Case)
            .filter(Case.analyst_verdict == "unreviewed")
            .all()
        )
    except Exception as exc:  # pragma: no cover - never 500
        logger.warning("learning_queue: load cases failed: %s", exc)
        return {"status": "error", "reason": str(exc), "items": [], "mode": "fallback"}

    # Пытаемся подключить ML-модель для оценки неопределённости.
    risk_model = None
    use_ml = False
    try:
        from app.ml import risk_model as _rm  # lazy / optional

        risk_model = _rm
        use_ml = True
    except Exception as exc:  # pragma: no cover - модуль отсутствует
        logger.info("learning_queue: risk_model unavailable, using risk_score heuristic: %s", exc)
        use_ml = False

    items: list[dict] = []
    mode = "fallback"

    for case in cases:
        risk = _f(getattr(case, "risk_score", 0.0))
        uncertainty = None
        item_mode = "risk_heuristic"

        if use_ml and risk_model is not None:
            try:
                ctx = risk_model._ctx_from_case_row(db, case)
                prediction = risk_model.predict(ctx)
                ml_score = _f(prediction.get("ml_score", risk))
                p = max(0.0, min(1.0, ml_score / 100.0))
                uncertainty = 1.0 - 2.0 * abs(p - 0.5)
                item_mode = prediction.get("mode", "real")
                if item_mode == "real":
                    mode = "real"
            except Exception as exc:  # pragma: no cover - предсказание упало
                logger.debug("learning_queue: predict failed for %s: %s", getattr(case, "id", "?"), exc)
                uncertainty = None

        if uncertainty is None:
            # Неопределённость по близости риска к 50.
            uncertainty = 1.0 - abs(risk - 50.0) / 50.0
            item_mode = "risk_heuristic"

        uncertainty = max(0.0, min(1.0, uncertainty))

        title = ""
        try:
            video = db.get(Video, case.video_id) if getattr(case, "video_id", None) else None
            title = _case_title(case, video)
        except Exception:  # pragma: no cover
            title = _case_title(case)

        items.append(
            {
                "case_id": getattr(case, "id", None),
                "title": title,
                "risk_score": round(risk, 1),
                "category": getattr(case, "category", "") or "",
                "uncertainty": round(uncertainty, 4),
                "analyst_verdict": getattr(case, "analyst_verdict", "unreviewed") or "unreviewed",
                "mode": item_mode,
            }
        )

    items.sort(key=lambda x: x["uncertainty"], reverse=True)
    items = items[:limit]

    return {
        "status": "ok",
        "mode": mode,
        "count": len(items),
        "items": items,
    }


# ---------------------------------------------------------------------------
# GET /cases/{case_id}/explain — объяснимость на уровне фрагмента
# ---------------------------------------------------------------------------
def _matched_phrases(case, video) -> list[dict]:
    """Совпавшие ключевые слова / индикаторы из case.indicators, risk_factors
    и лексикона категорий risk_engine, взвешенные по встречаемости в тексте.
    """
    phrases: dict[str, float] = {}

    text_parts: list[str] = []
    if video is not None:
        text_parts.append((getattr(video, "transcript", "") or ""))
    text_parts.append((getattr(case, "summary", "") or ""))
    text = " ".join(text_parts).lower()

    # 1. Индикаторы кейса (могут быть строками или объектами).
    indicators = getattr(case, "indicators", None) or []
    for ind in indicators:
        phrase = ""
        weight = 1.0
        if isinstance(ind, dict):
            phrase = str(ind.get("term") or ind.get("phrase") or ind.get("name") or ind.get("label") or "").strip()
            weight = _f(ind.get("weight"), 1.0)
        else:
            phrase = str(ind).strip()
        if phrase:
            phrases[phrase] = max(phrases.get(phrase, 0.0), weight)

    # 2. risk_factors кейса (детали/каналы).
    factors = getattr(case, "risk_factors", None) or []
    for fac in factors:
        if isinstance(fac, dict):
            detail = str(fac.get("detail") or fac.get("phrase") or "").strip()
            wlabel = str(fac.get("weight") or "").strip().lower()
            wmap = {"high": 3.0, "medium": 2.0, "low": 1.0}
            if detail:
                phrases[detail] = max(phrases.get(detail, 0.0), wmap.get(wlabel, 1.0))
        elif fac:
            phrases[str(fac).strip()] = max(phrases.get(str(fac).strip(), 0.0), 1.0)

    # 3. Лексикон категории из risk_engine — фразы, реально встретившиеся в тексте.
    try:
        from app.risk_engine import CATEGORY_KEYWORDS  # lazy

        category = getattr(case, "category", "") or ""
        keywords = CATEGORY_KEYWORDS.get(category, [])
        if not keywords:
            # если категория не совпала — пройдёмся по всем лексиконам
            keywords = [kw for kws in CATEGORY_KEYWORDS.values() for kw in kws]
        for kw in keywords:
            if kw and text and kw in text:
                count = text.count(kw)
                phrases[kw] = max(phrases.get(kw, 0.0), float(count))
    except Exception as exc:  # pragma: no cover
        logger.debug("explain: lexicon match failed: %s", exc)

    out = [
        {"phrase": phrase, "weight": round(float(weight), 3)}
        for phrase, weight in phrases.items()
        if phrase
    ]
    out.sort(key=lambda x: x["weight"], reverse=True)
    return out[:12]


@router.get("/cases/{case_id}/explain")
def explain_case(case_id: str, db: Session = Depends(get_db)):
    """Объяснимость кейса: вклад каждого канала, совпавшие фразы и объекты.

    Использует per-channel поля Case (risk_speech/ocr/visual/metadata/network)
    и веса каналов из ``app.risk_engine.active_weights()`` для расчёта вклада.
    """
    try:
        from app.models import Case, Video  # lazy

        case = db.get(Case, case_id)
    except Exception as exc:  # pragma: no cover - never 500
        logger.warning("explain_case: load failed for %s: %s", case_id, exc)
        return {
            "status": "error",
            "reason": str(exc),
            "case_id": case_id,
            "channels": [],
            "top_phrases": [],
            "objects": [],
            "summary_ru": "Не удалось загрузить кейс для объяснения.",
        }

    if case is None:
        return {
            "status": "not_found",
            "case_id": case_id,
            "channels": [],
            "top_phrases": [],
            "objects": [],
            "summary_ru": f"Кейс {case_id} не найден.",
        }

    # Веса каналов (с мягким fallback на равные веса).
    try:
        from app.risk_engine import active_weights  # lazy

        weights = active_weights() or {}
    except Exception as exc:  # pragma: no cover
        logger.debug("explain_case: active_weights failed: %s", exc)
        weights = {}
    if not weights:
        weights = {k: 0.2 for k in _CHANNEL_FIELDS}

    # Взвешенный вклад каждого канала.
    raw: dict[str, float] = {}
    values: dict[str, float] = {}
    for channel, field in _CHANNEL_FIELDS.items():
        val = _f(getattr(case, field, 0.0))
        values[channel] = val
        w = _f(weights.get(channel, 0.0))
        raw[channel] = val * w

    total = sum(raw.values())
    channels: list[dict] = []
    for channel in _CHANNEL_FIELDS:
        contribution_pct = (raw[channel] / total * 100.0) if total > 0 else 0.0
        channels.append(
            {
                "channel": _CHANNEL_RU.get(channel, channel),
                "channel_key": channel,
                "value": round(values[channel], 1),
                "weight": round(_f(weights.get(channel, 0.0)), 3),
                "contribution_pct": round(contribution_pct, 1),
            }
        )
    channels.sort(key=lambda c: c["contribution_pct"], reverse=True)

    # Видео для текста транскрипта.
    video = None
    try:
        video = db.get(Video, case.video_id) if getattr(case, "video_id", None) else None
    except Exception:  # pragma: no cover
        video = None

    top_phrases = _matched_phrases(case, video)

    # Обнаруженные объекты.
    objects: list = []
    try:
        detected = getattr(case, "detected_objects", None) or []
        for obj in detected:
            if isinstance(obj, dict):
                label = obj.get("label") or obj.get("name") or obj.get("object") or ""
                conf = obj.get("confidence") or obj.get("score")
                entry = {"label": str(label)}
                if conf is not None:
                    entry["confidence"] = round(_f(conf), 3)
                objects.append(entry)
            elif obj:
                objects.append({"label": str(obj)})
    except Exception as exc:  # pragma: no cover
        logger.debug("explain_case: objects failed: %s", exc)

    # Сводка на русском — какие сигналы дали основной вклад.
    summary_ru = _build_summary_ru(case, channels, top_phrases, objects)

    return {
        "status": "ok",
        "case_id": case_id,
        "risk_score": round(_f(getattr(case, "risk_score", 0.0)), 1),
        "category": getattr(case, "category", "") or "",
        "channels": channels,
        "top_phrases": top_phrases,
        "objects": objects,
        "summary_ru": summary_ru,
    }


def _build_summary_ru(case, channels, top_phrases, objects) -> str:
    """Детерминированная русская сводка о вкладе сигналов."""
    risk = round(_f(getattr(case, "risk_score", 0.0)), 1)
    category = getattr(case, "category", "") or "не определена"
    parts: list[str] = [f"Итоговый риск {risk} из 100, категория: {category}."]

    significant = [c for c in channels if c["contribution_pct"] >= 1.0]
    if significant:
        lead = significant[0]
        names = ", ".join(
            f"{c['channel']} ({c['contribution_pct']}%)" for c in significant[:3]
        )
        parts.append(
            f"Основной вклад дал канал «{lead['channel']}». Ведущие сигналы: {names}."
        )
    else:
        parts.append("Сигналы по каналам слабые либо отсутствуют.")

    if top_phrases:
        phrases = ", ".join(p["phrase"] for p in top_phrases[:4])
        parts.append(f"Совпавшие ключевые фразы/индикаторы: {phrases}.")

    if objects:
        labels = ", ".join(str(o.get("label", "")) for o in objects[:4] if o.get("label"))
        if labels:
            parts.append(f"Обнаруженные объекты в кадре: {labels}.")

    return " ".join(parts)


# ---------------------------------------------------------------------------
# GET /risk/calibration — качество модели по подтверждённым вердиктам
# ---------------------------------------------------------------------------
@router.get("/risk/calibration")
def risk_calibration(db: Session = Depends(get_db)):
    """Качество скоринга по кейсам с вердиктом аналитика.

    Учитываем кейсы с ``analyst_verdict`` in (confirmed, escalated, dismissed).
    Высокий риск — это ``risk_score >= 70``.

    Метрики:
        confirmed_high  — высокий риск и вердикт confirmed/escalated (верно)
        dismissed_high  — высокий риск, но dismissed (ложные срабатывания)
        confirmed_low   — низкий риск, но подтверждён (пропуски)
        precision = confirmed_high / (confirmed_high + dismissed_high)
        accuracy  — доля правильных решений по порогу 70
    """
    high_threshold = 70.0

    try:
        from app.models import Case  # lazy

        cases = (
            db.query(Case)
            .filter(Case.analyst_verdict.in_(tuple(_REVIEWED_VERDICTS | {"escalated"})))
            .all()
        )
    except Exception as exc:  # pragma: no cover - never 500
        logger.warning("risk_calibration: load failed: %s", exc)
        return {
            "status": "error",
            "reason": str(exc),
            "precision": 0.0,
            "accuracy": 0.0,
            "reviewed": 0,
            "confirmed": 0,
            "dismissed": 0,
            "avg_risk_confirmed": 0.0,
            "avg_risk_dismissed": 0.0,
            "note": "Не удалось загрузить кейсы для калибровки.",
        }

    confirmed_high = 0
    dismissed_high = 0
    confirmed_low = 0
    confirmed = 0
    dismissed = 0
    sum_risk_confirmed = 0.0
    sum_risk_dismissed = 0.0

    for case in cases:
        verdict = (getattr(case, "analyst_verdict", "") or "").lower()
        risk = _f(getattr(case, "risk_score", 0.0))
        is_high = risk >= high_threshold

        if verdict in _POSITIVE_VERDICTS:
            confirmed += 1
            sum_risk_confirmed += risk
            if is_high:
                confirmed_high += 1
            else:
                confirmed_low += 1
        elif verdict in _NEGATIVE_VERDICTS:
            dismissed += 1
            sum_risk_dismissed += risk
            if is_high:
                dismissed_high += 1

    reviewed = confirmed + dismissed

    # precision: из помеченных как высокий риск — доля действительно подтверждённых.
    denom_prec = confirmed_high + dismissed_high
    precision = (confirmed_high / denom_prec) if denom_prec > 0 else 0.0

    # accuracy: правильные решения по порогу 70.
    #   верно-положительные: confirmed_high
    #   верно-отрицательные: dismissed с риском < 70
    dismissed_low = dismissed - dismissed_high
    correct = confirmed_high + dismissed_low
    accuracy = (correct / reviewed) if reviewed > 0 else 0.0

    avg_risk_confirmed = (sum_risk_confirmed / confirmed) if confirmed > 0 else 0.0
    avg_risk_dismissed = (sum_risk_dismissed / dismissed) if dismissed > 0 else 0.0

    # Предупреждение о дрейфе: если средний риск отклонённых высок —
    # модель систематически переоценивает безопасные кейсы.
    note_parts: list[str] = []
    if reviewed == 0:
        note_parts.append("Недостаточно проверенных кейсов для оценки калибровки.")
    else:
        note_parts.append(
            f"Проверено {reviewed} кейсов: подтверждено {confirmed}, отклонено {dismissed}."
        )
        note_parts.append(
            f"Точность (precision) по порогу {int(high_threshold)}: {round(precision * 100, 1)}%."
        )
        if avg_risk_dismissed >= high_threshold:
            note_parts.append(
                f"Внимание: средний риск отклонённых кейсов высок ({round(avg_risk_dismissed, 1)}) "
                "— модель завышает оценки, возможен дрейф порога."
            )
        elif dismissed_high > confirmed_high and dismissed_high > 0:
            note_parts.append(
                "Внимание: ложных срабатываний при высоком риске больше, чем подтверждений."
            )
        if confirmed_low > 0:
            note_parts.append(
                f"Пропусков (подтверждено при низком риске): {confirmed_low}."
            )

    return {
        "status": "ok",
        "precision": round(precision, 4),
        "accuracy": round(accuracy, 4),
        "reviewed": reviewed,
        "confirmed": confirmed,
        "dismissed": dismissed,
        "confirmed_high": confirmed_high,
        "dismissed_high": dismissed_high,
        "confirmed_low": confirmed_low,
        "avg_risk_confirmed": round(avg_risk_confirmed, 1),
        "avg_risk_dismissed": round(avg_risk_dismissed, 1),
        "high_threshold": high_threshold,
        "note": " ".join(note_parts),
    }

"""OpenAI provider — chat completions + embeddings (the platform's only LLM).

Capability-gated: activates when OPENAI_API_KEY is present, otherwise reports
fallback so every caller can degrade to a deterministic Russian response. All
network calls are bounded by a timeout and never raise to the request path.
"""
from __future__ import annotations

import logging

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.openai")

_PROVIDER = "ai.openai"
_client = None
_recorded = False


def _model() -> str:
    return env("OPENAI_MODEL", "gpt-4o-mini")


def _embed_model() -> str:
    return env("OPENAI_EMBED_MODEL", "text-embedding-3-small")


def available() -> bool:
    return bool(env("OPENAI_API_KEY")) and has_module("openai")


def mode() -> str:
    m = "real" if available() else ("disabled" if not has_module("openai") else "fallback")
    global _recorded
    if not _recorded:
        record(_PROVIDER, m, f"model={_model()}" if m == "real"
               else ("openai package missing" if m == "disabled" else "OPENAI_API_KEY not set"))
        _recorded = True
    return m


def _get_client():
    global _client
    if _client is None:
        from openai import OpenAI  # lazy

        kwargs = {"api_key": env("OPENAI_API_KEY"), "timeout": 30.0}
        base = env("OPENAI_BASE_URL")
        if base:
            kwargs["base_url"] = base
        _client = OpenAI(**kwargs)
    return _client


def chat(
    system: str,
    user: str,
    *,
    history: list[dict] | None = None,
    temperature: float = 0.2,
    max_tokens: int = 900,
    response_format: dict | None = None,
) -> dict:
    """Return {"text": str, "mode": "real"|"fallback"}.

    On any failure the caller is expected to supply its own deterministic
    Russian fallback; here we return mode='fallback' with empty text.
    """
    if not available():
        mode()
        return {"text": "", "mode": "fallback"}

    from app import llm_budget as _b
    import time as _t

    # Кэш — одинаковый запрос не оплачивается дважды.
    ckey = _b.key_for("chat", _model(), system, user, temperature, max_tokens,
                       str(history or ""), str(response_format or ""))
    cached = _b.cache_get(ckey)
    if cached is not None:
        _b.record("chat", "cache")
        return {"text": cached, "mode": "real", "cached": True}

    # Дневной лимит токенов и rate-limit — защита от перерасхода.
    if not _b.budget_ok():
        _b.record("chat", "budget")
        logger.warning("OpenAI daily token budget exhausted — fallback")
        return {"text": "", "mode": "fallback", "reason": "budget"}
    if not _b.rpm_ok():
        _b.record("chat", "rate")
        return {"text": "", "mode": "fallback", "reason": "rate_limit"}

    t0 = _t.perf_counter()
    try:
        client = _get_client()
        messages = [{"role": "system", "content": system}]
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": user})
        create_kwargs = {
            "model": _model(),
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format:
            create_kwargs["response_format"] = response_format
        resp = client.chat.completions.create(**create_kwargs)
        text = resp.choices[0].message.content or ""
        toks = getattr(getattr(resp, "usage", None), "total_tokens", 0) or 0
        _b.budget_add(toks)
        _b.record("chat", "real", toks, _t.perf_counter() - t0)
        _b.cache_set(ckey, text)
        record(_PROVIDER, "real", f"model={_model()}")
        return {"text": text, "mode": "real"}
    except Exception as exc:  # noqa: BLE001
        _b.record("chat", "error", 0, _t.perf_counter() - t0)
        logger.warning("OpenAI chat failed: %s", exc)
        return {"text": "", "mode": "fallback", "error": str(exc)[:160]}


CATEGORIES_RU = [
    "Investment Fraud", "Pyramid Scheme", "Illegal Gambling", "Crypto Scam", "Giveaway Scam",
]


def _loads_json_lenient(text: str) -> dict:
    """Parse JSON that may be wrapped in markdown fences or surrounded by prose.

    gpt-4o-mini occasionally returns ```json ... ``` or wraps the object in a
    sentence even when asked for strict JSON (the cause of the historical
    "Expecting value: line 1 column 1" failures). Strip fences, then fall back to
    the outermost {...} slice. Raises on empty/garbage input.
    """
    import json as _json

    s = (text or "").strip()
    if not s:
        raise ValueError("empty LLM response")
    if s.startswith("```"):
        s = s.strip("`")
        if s[:4].lower() == "json":
            s = s[4:]
        s = s.strip()
    try:
        return _json.loads(s)
    except _json.JSONDecodeError:
        start, end = s.find("{"), s.rfind("}")
        if start != -1 and end > start:
            return _json.loads(s[start : end + 1])
        raise


def classify(text: str) -> dict:
    """LLM-классификация мошеннической схемы (любой язык).

    Возвращает {category, language, scheme, indicators, confidence, mode}. При
    отсутствии ключа/ошибке -> mode='fallback' (вызывающая сторона использует
    лексический детектор)."""
    if not available() or not text.strip():
        mode()
        return {"mode": "fallback"}
    try:
        import json as _json

        sys = (
            "Ты — аналитик финансовой разведки. Определи тип мошенничества в тексте. "
            "Категория строго одна из: " + ", ".join(CATEGORIES_RU) + ". "
            "Верни СТРОГО JSON: {\"category\": \"...\", \"language\": \"ISO-код\", "
            "\"scheme\": \"краткое описание схемы на русском\", "
            "\"indicators\": [\"ключевые признаки на русском\"], \"confidence\": 0-100}."
        )
        r = chat(sys, text[:4000], temperature=0.0, max_tokens=500,
                 response_format={"type": "json_object"})
        if r["mode"] != "real" or not r["text"]:
            return {"mode": "fallback"}
        data = _loads_json_lenient(r["text"])
        cat = data.get("category", "")
        if cat not in CATEGORIES_RU:
            cat = "Investment Fraud"
        return {
            "mode": "real", "category": cat, "language": data.get("language", ""),
            "scheme": data.get("scheme", ""), "indicators": data.get("indicators", []) or [],
            "confidence": float(data.get("confidence", 0) or 0),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("classify failed: %s", exc)
        return {"mode": "fallback", "error": str(exc)[:160]}


_ASSESS_SYS = (
    "Ты — аналитик финансовой разведки. Оцени контент на наличие признаков ФИНАНСОВОГО "
    "мошенничества (инвестиции, пирамиды, нелегальный гэмблинг, крипта, мошеннические розыгрыши). "
    "ВАЖНО: если это обычный/безвредный контент (мем, игра, кино, природа, спорт и т.п.) — "
    "честно поставь is_fraud=false, низкий риск и категорию «Без признаков мошенничества». "
    "Не выдумывай мошенничество там, где его нет. Категория при is_fraud=true строго одна из: "
    + ", ".join(CATEGORIES_RU) + ". Верни СТРОГО JSON: {\"is_fraud\": bool, \"category\": \"...\", "
    "\"risk\": 0-100, \"severity\": \"critical|high|medium|low\", "
    "\"summary\": \"честное описание контента на русском (2-3 предложения)\", "
    "\"manipulation\": 0-100, \"indicators\": [\"признаки на русском\"]}."
)


def _assess_usr(content_text: str, objects: list | None = None) -> str:
    usr = f"Контент: {content_text[:4000]}"
    obj_str = ", ".join(str(o) for o in (objects or []))
    if obj_str:
        usr += f"\nРаспознанные объекты на изображении: {obj_str}"
    return usr


def _normalize_assessment(d: dict, mode_label: str) -> dict:
    """Coerce a raw assessment dict (from OpenAI or Ollama) into the canonical return shape."""
    is_fraud = bool(d.get("is_fraud", False))
    cat = d.get("category", "Без признаков мошенничества")
    if is_fraud and cat not in CATEGORIES_RU:
        cat = "Investment Fraud"
    if not is_fraud:
        cat = "Без признаков мошенничества"
    risk = max(0.0, min(100.0, float(d.get("risk", 0) or 0)))
    sev = d.get("severity", "low")
    if sev not in ("critical", "high", "medium", "low"):
        sev = "critical" if risk >= 85 else "high" if risk >= 70 else "medium" if risk >= 45 else "low"
    return {
        "mode": mode_label, "is_fraud": is_fraud, "category": cat, "risk": round(risk, 1),
        "severity": sev, "summary": d.get("summary", ""),
        "manipulation": max(0.0, min(100.0, float(d.get("manipulation", 0) or 0))),
        "indicators": d.get("indicators", []) or [],
    }


def _assess_ollama(content_text: str, objects: list | None = None) -> dict | None:
    """Локальная оценка через Ollama (mistral). PRIMARY, если OLLAMA_BASE_URL задан и узел
    доступен; иначе None → fallback на OpenAI. Тот же return shape (mode='ollama')."""
    from app.providers import ollama

    if not ollama.reachable():
        return None
    text = ollama.generate(
        ollama.model_text(), _assess_usr(content_text, objects), system=_ASSESS_SYS,
        fmt="json", timeout=float(env("OLLAMA_TEXT_TIMEOUT", "45")),
    )
    d = ollama.loads_json(text) if text else None
    if not isinstance(d, dict):
        return None
    return _normalize_assessment(d, "ollama")


def assess(content_text: str, objects: list | None = None) -> dict:
    """Честная оценка контента: мошенничество ИЛИ нет.

    Приоритет: 1) Ollama (mistral, локально) → 2) OpenAI (gpt-4o-mini) → 3) fallback.
    Возвращает {mode, is_fraud, category, risk(0-100), severity, summary(RU),
    manipulation(0-100), indicators[]}. Если контент не относится к финансовому
    мошенничеству — is_fraud=false, низкий риск, категория «Без признаков мошенничества».
    """
    if not content_text.strip():
        return {"mode": "fallback"}
    # 1) Local Ollama first (None when OLLAMA_BASE_URL unset or node unreachable).
    ollama_result = _assess_ollama(content_text, objects)
    if ollama_result is not None:
        return ollama_result
    # 2) OpenAI.
    if not available():
        mode()
        return {"mode": "fallback"}
    try:
        r = chat(_ASSESS_SYS, _assess_usr(content_text, objects), temperature=0.0,
                 max_tokens=600, response_format={"type": "json_object"})
        if r["mode"] != "real" or not r["text"]:
            return {"mode": "fallback"}
        d = _loads_json_lenient(r["text"])
        return _normalize_assessment(d, "real")
    except Exception as exc:  # noqa: BLE001
        logger.warning("assess failed: %s", exc)
        return {"mode": "fallback", "error": str(exc)[:160]}


def translate_ru(text: str) -> dict:
    """Перевод текста на русский. {text, mode}."""
    if not available() or not text.strip():
        mode()
        return {"text": "", "mode": "fallback"}
    r = chat(
        "Переведи текст на русский язык. Верни только перевод, без пояснений.",
        text[:6000], temperature=0.0, max_tokens=1500,
    )
    return {"text": r.get("text", ""), "mode": r.get("mode", "fallback")}


def embed(texts: list[str]) -> dict:
    """Return {"vectors": list[list[float]] | None, "mode": str}."""
    if not available() or not texts:
        mode()
        return {"vectors": None, "mode": "fallback"}

    from app import llm_budget as _b
    if not _b.budget_ok():
        _b.record("embed", "budget")
        return {"vectors": None, "mode": "fallback", "reason": "budget"}
    try:
        client = _get_client()
        resp = client.embeddings.create(model=_embed_model(), input=texts)
        toks = getattr(getattr(resp, "usage", None), "total_tokens", 0) or 0
        _b.budget_add(toks)
        _b.record("embed", "real", toks)
        record(_PROVIDER, "real", f"embed={_embed_model()}")
        return {"vectors": [d.embedding for d in resp.data], "mode": "real"}
    except Exception as exc:  # noqa: BLE001
        _b.record("embed", "error")
        logger.warning("OpenAI embeddings failed: %s", exc)
        return {"vectors": None, "mode": "fallback", "error": str(exc)[:160]}

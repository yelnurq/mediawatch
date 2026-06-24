"""OpenAI Vision + аудио-транскрипция для загруженных медиа.

Изображения/скриншоты → gpt-4o (текст на экране, объекты, признаки манипуляции).
Аудио → OpenAI Whisper API (whisper-1). Всё gated на OPENAI_API_KEY; при отсутствии
ключа или ошибке возвращается graceful-fallback (mode='fallback'), а вызывающая
сторона анализирует то, что есть (подпись/текст).
"""
from __future__ import annotations

import base64
import json
import logging

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.vision")
_PROVIDER = "ai.vision"


def _vision_model() -> str:
    return env("OPENAI_VISION_MODEL", "gpt-4o")


def available() -> bool:
    return bool(env("OPENAI_API_KEY")) and has_module("openai")


def mode() -> str:
    m = "real" if available() else ("disabled" if not has_module("openai") else "fallback")
    record(_PROVIDER, m, f"model={_vision_model()}" if m == "real" else "OPENAI_API_KEY not set")
    return m


def _client():
    from app.providers.openai_llm import _get_client

    return _get_client()


VISION_PROMPT_RU = (
    "Ты — аналитик финансовой разведки. Проанализируй изображение (скриншот поста/видео-кадр) "
    "на предмет мошенничества (инвестиции, пирамиды, нелегальный гэмблинг, крипта, розыгрыши, "
    "краш-игры: Aviator, Lucky Jet, Spribe — множители 1.5x/4.06x, кнопки «Ставка»/«Играть на деньги»/«Вывести»). "
    "Верни СТРОГО JSON без пояснений: {"
    "\"ocr_text\": \"весь распознанный текст\", "
    "\"objects\": [\"заметные объекты/сцены на изображении\"], "
    "\"brands\": [\"узнаваемые бренды/логотипы казино, букмекеров, бирж, платёжных систем (напр. 1xBet, Aviator, Binance) — пусто если нет\"], "
    "\"is_fake_payout\": true/false (изображён ли поддельный скриншот выплаты/баланса/выигрыша как приманка), "
    "\"qr_present\": true/false (есть ли QR-код в кадре), "
    "\"manipulation_notes\": \"кратко про приёмы манипуляции на русском\", "
    "\"transcript_like\": \"связный текст обращения к зрителю на русском\"}."
)


# Compact prompt tuned for SMALL local vision models (llava). The verbose schema in
# VISION_PROMPT_RU above makes 13B models echo the field *descriptions* back as values, so
# the local path uses short field hints and an explicit "fill with real findings" instruction.
OLLAMA_VISION_PROMPT_RU = (
    "Изучи изображение (скриншот поста или кадр видео) и найди признаки финансового "
    "мошенничества: онлайн-казино и краш-игры (Aviator, Lucky Jet, Spribe — множители вида "
    "1.5x, 4.06x, кнопки «Ставка», «Играть на деньги», «Вывести»), букмекеры/ставки, "
    "финансовые пирамиды, крипта, розыгрыши, промокоды/бонусы, поддельные скриншоты выплат.\n"
    "Верни ТОЛЬКО валидный JSON c РЕАЛЬНЫМИ данными именно с этого изображения. "
    "НЕ копируй подсказки и примеры из полей; пиши только то, что РЕАЛЬНО видишь на картинке.\n"
    "{"
    "\"ocr_text\": весь текст, который реально виден на изображении (строка, пусто если текста нет), "
    "\"objects\": список того, что реально изображено (пустой список если ничего), "
    "\"brands\": названия брендов казино/букмекеров, которые РЕАЛЬНО видны на изображении "
    "(пустой список, если ни одного не видно — НЕ выдумывай), "
    "\"is_fake_payout\": true или false, "
    "\"qr_present\": true или false, "
    "\"manipulation_notes\": краткая заметка на русском, "
    "\"transcript_like\": \"\""
    "}"
)

# llava frequently echoes the prompt's brand examples verbatim — if many of these appear at
# once it is almost certainly a hallucinated echo, not a real multi-brand screenshot.
_EXAMPLE_BRANDS = {"1xbet", "mostbet", "pin-up", "pinup", "1win", "melbet", "aviator", "binance"}

# Substrings that mean the model parroted the schema instead of analysing the picture.
_ECHO_MARKERS = (
    "распознанный текст", "заметные объекты", "узнаваемые бренды", "пусто если",
    "true/false", "название брендов", "что изображено", "строка,", "список того",
)


def _is_echo(value) -> bool:
    s = " ".join(value) if isinstance(value, list) else str(value or "")
    s = s.lower()
    return any(m in s for m in _ECHO_MARKERS)


def _analyze_ollama(image_bytes: bytes, mime: str = "image/png") -> dict | None:
    """Локальный анализ изображения через Ollama (llava). PRIMARY, если OLLAMA_BASE_URL задан
    и узел доступен; иначе None → fallback на OpenAI Vision. Возвращает тот же 7-ключевой dict
    (mode='ollama'). Если модель вернула «эхо» схемы (частая болезнь 13B-моделей) — возвращаем
    None, чтобы пайплайн ушёл на надёжный OpenAI Vision, а не записал мусор."""
    from app.providers import ollama

    if not ollama.reachable():
        return None
    text = ollama.generate(
        ollama.model_vision(), OLLAMA_VISION_PROMPT_RU, images=[image_bytes], fmt="json",
        timeout=float(env("OLLAMA_VISION_TIMEOUT", "60")),
    )
    data = ollama.loads_json(text) if text else None
    if not isinstance(data, dict):
        return None
    ocr = data.get("ocr_text", "") or ""
    objects = data.get("objects", []) or []
    brands = data.get("brands", []) or []
    notes = data.get("manipulation_notes", "") or ""
    # Reject schema-echo / placeholder output → fall back to OpenAI for real analysis.
    if _is_echo(ocr) or _is_echo(objects) or _is_echo(brands) or _is_echo(notes):
        logger.warning("ollama vision returned schema-echo; falling back to OpenAI")
        return None
    # Drop hallucinated brand-example echoes (llava parroting the prompt's brand list).
    if len([b for b in brands if str(b).strip().lower() in _EXAMPLE_BRANDS]) >= 4:
        logger.warning("ollama vision echoed the example brand list; dropping brands")
        brands = []
    record(_PROVIDER, "real", f"ollama={ollama.model_vision()}")
    return {
        "mode": "ollama",
        "ocr_text": ocr,
        "objects": objects if not _is_echo(objects) else [],
        "brands": brands if not _is_echo(brands) else [],
        "is_fake_payout": bool(data.get("is_fake_payout", False)),
        "qr_present": bool(data.get("qr_present", False)),
        "manipulation_notes": notes,
        "transcript_like": data.get("transcript_like", "") or "",
    }


def analyze_image(image_bytes: bytes, mime: str = "image/png") -> dict:
    """Анализ изображения. Приоритет: 1) Ollama (llava, локально) → 2) OpenAI Vision (gpt-4o)
    → 3) graceful-fallback. Возвращает dict с распознанными текстом/объектами/брендами/
    признаком фейковой выплаты/QR/манипуляцией."""
    base_fallback = {
        "mode": "fallback", "ocr_text": "", "objects": [], "brands": [],
        "is_fake_payout": False, "qr_present": False, "manipulation_notes": "",
        "transcript_like": "",
    }
    # 1) Local Ollama first (no-op/None when OLLAMA_BASE_URL unset or node unreachable).
    ollama_result = _analyze_ollama(image_bytes, mime)
    if ollama_result is not None:
        return ollama_result
    # 2) OpenAI Vision.
    if not available():
        mode()
        return base_fallback
    try:
        b64 = base64.b64encode(image_bytes).decode()
        resp = _client().chat.completions.create(
            model=_vision_model(),
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": VISION_PROMPT_RU},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                ],
            }],
            temperature=0.1,
            max_tokens=900,
            response_format={"type": "json_object"},
        )
        record(_PROVIDER, "real", f"model={_vision_model()}")
        data = json.loads(resp.choices[0].message.content or "{}")
        return {
            "mode": "real",
            "ocr_text": data.get("ocr_text", ""),
            "objects": data.get("objects", []) or [],
            "brands": data.get("brands", []) or [],
            "is_fake_payout": bool(data.get("is_fake_payout", False)),
            "qr_present": bool(data.get("qr_present", False)),
            "manipulation_notes": data.get("manipulation_notes", ""),
            "transcript_like": data.get("transcript_like", ""),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("vision analyze_image failed: %s", exc)
        return {**base_fallback, "error": str(exc)[:160]}


def transcribe_audio(audio_bytes: bytes, filename: str = "audio.mp3") -> dict:
    """Транскрипция аудио через OpenAI Whisper API. Возвращает {text, mode}."""
    if not available():
        mode()
        return {"text": "", "mode": "fallback"}
    try:
        import io

        f = io.BytesIO(audio_bytes)
        f.name = filename
        resp = _client().audio.transcriptions.create(model="whisper-1", file=f)
        record(_PROVIDER, "real", "whisper-1")
        return {"text": getattr(resp, "text", "") or "", "mode": "real"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("vision transcribe_audio failed: %s", exc)
        return {"text": "", "mode": "fallback", "error": str(exc)[:160]}

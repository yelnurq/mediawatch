"""QR-код декодер для загруженных кадров/скриншотов.

QR — главный механизм воронки в гэмблинг/крипто-схемах (ведёт в Telegram/на сайт).
Декодируем локально через pyzbar (системная libzbar0). Лениво и graceful: при
отсутствии библиотеки возвращаем пустой список, не ломая загрузку.
"""
from __future__ import annotations

import io
import logging

from app.capabilities import has_module, record

logger = logging.getLogger("amw.qr")


def available() -> bool:
    return has_module("pyzbar") and has_module("PIL")


def decode(image_bytes: bytes) -> list[str]:
    """Вернуть список распознанных строк QR-кодов (URL/telegram/текст)."""
    if not image_bytes or not available():
        record("vision.qr", "fallback" if image_bytes else "disabled",
               "pyzbar/Pillow недоступны" if not available() else "нет данных")
        return []
    try:
        from PIL import Image  # lazy
        from pyzbar.pyzbar import decode as zbar_decode  # lazy

        img = Image.open(io.BytesIO(image_bytes))
        out: list[str] = []
        for sym in zbar_decode(img):
            try:
                val = sym.data.decode("utf-8", "ignore").strip()
            except Exception:  # noqa: BLE001
                val = ""
            if val and val not in out:
                out.append(val)
        record("vision.qr", "real", f"{len(out)} QR")
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("qr decode failed: %s", exc)
        return []

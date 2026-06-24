"""Perceptual hashing загруженных изображений/кадров.

Используется для детекции перезаливов одного ролика по сети аккаунтов
(координированное распространение). Лениво через imagehash+Pillow; graceful.
"""
from __future__ import annotations

import io
import logging

from app.capabilities import has_module

logger = logging.getLogger("amw.phash")


def available() -> bool:
    return has_module("imagehash") and has_module("PIL")


def phash(image_bytes: bytes) -> str | None:
    """64-битный перцептивный хеш в hex; None при недоступности."""
    if not image_bytes or not available():
        return None
    try:
        import imagehash  # lazy
        from PIL import Image  # lazy

        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        return str(imagehash.phash(img))
    except Exception as exc:  # noqa: BLE001
        logger.warning("phash failed: %s", exc)
        return None


def hamming(a: str, b: str) -> int:
    """Расстояние Хэмминга между двумя hex-phash (меньше = похожее)."""
    if not a or not b or len(a) != len(b):
        return 64
    try:
        ia, ib = int(a, 16), int(b, 16)
        return bin(ia ^ ib).count("1")
    except ValueError:
        return 64

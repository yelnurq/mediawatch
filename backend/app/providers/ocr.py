"""Real OCR provider.

Extracts text + bounding boxes from a single image frame. Three tiers:

1. **PaddleOCR** (``paddleocr`` + ``paddlepaddle``) — best quality, multilingual.
   Language taken from ``OCR_LANG`` (default ``en``). Returns mode ``real``.
2. **pytesseract** (``pytesseract`` + a Tesseract binary) — uses
   ``image_to_data`` for word-level text, confidence and bbox. mode ``fallback``.
3. Nothing installed → empty list, mode ``disabled``.

Heavy deps are imported lazily inside functions and wrapped in try/except so the
base image always boots. On any missing dependency / model the provider records
its mode through ``app.capabilities`` and returns gracefully — it never raises.
"""
from __future__ import annotations

import logging
from typing import Any

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.providers.ocr")

_PROVIDER = "ocr"


def mode() -> str:
    """Best OCR mode currently available, without doing any work."""
    if has_module("paddleocr", "paddle"):
        return "real"
    if has_module("pytesseract"):
        return "fallback"
    return "disabled"


# ---------------------------------------------------------------------------
# Lazy singletons
# ---------------------------------------------------------------------------
_paddle_engine: Any = None
_paddle_failed = False


def _get_paddle() -> Any:
    """Build (once) and cache a PaddleOCR engine, or return None on failure."""
    global _paddle_engine, _paddle_failed
    if _paddle_engine is not None:
        return _paddle_engine
    if _paddle_failed:
        return None
    try:
        from paddleocr import PaddleOCR  # type: ignore
    except Exception as exc:  # ImportError or native lib errors
        _paddle_failed = True
        logger.warning("PaddleOCR unavailable: %s", exc)
        return None
    lang = env("OCR_LANG", "en") or "en"
    try:
        _paddle_engine = PaddleOCR(use_angle_cls=True, lang=lang, show_log=False)
    except TypeError:
        # Newer PaddleOCR releases dropped some kwargs.
        try:
            _paddle_engine = PaddleOCR(lang=lang)
        except Exception as exc:
            _paddle_failed = True
            logger.warning("PaddleOCR init failed: %s", exc)
            return None
    except Exception as exc:
        _paddle_failed = True
        logger.warning("PaddleOCR init failed: %s", exc)
        return None
    return _paddle_engine


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------
def _quad_to_xywh(quad: Any) -> list[int]:
    """Convert a 4-point polygon [[x,y],...] to an integer [x, y, w, h] box."""
    try:
        xs = [float(p[0]) for p in quad]
        ys = [float(p[1]) for p in quad]
        x0, y0 = min(xs), min(ys)
        x1, y1 = max(xs), max(ys)
        return [int(round(x0)), int(round(y0)), int(round(x1 - x0)), int(round(y1 - y0))]
    except Exception:
        return [0, 0, 0, 0]


# ---------------------------------------------------------------------------
# PaddleOCR backend
# ---------------------------------------------------------------------------
def _run_paddle(image_path: str) -> list[dict] | None:
    engine = _get_paddle()
    if engine is None:
        return None
    try:
        raw = engine.ocr(image_path, cls=True)
    except TypeError:
        try:
            raw = engine.ocr(image_path)
        except Exception as exc:
            logger.warning("PaddleOCR inference failed: %s", exc)
            return None
    except Exception as exc:
        logger.warning("PaddleOCR inference failed: %s", exc)
        return None

    results: list[dict] = []
    # raw is typically [[ [quad, (text, conf)], ... ]] (one list per image).
    if not raw:
        return results
    pages = raw
    # Unwrap the single-image outer list when present.
    if len(raw) == 1 and isinstance(raw[0], list):
        pages = raw[0]
    for line in pages or []:
        if not line:
            continue
        try:
            quad, payload = line[0], line[1]
            text = str(payload[0])
            conf = float(payload[1])
        except (IndexError, TypeError, ValueError):
            continue
        if not text.strip():
            continue
        results.append(
            {
                "text": text,
                "confidence": round(conf, 4),
                "bbox": _quad_to_xywh(quad),
            }
        )
    return results


# ---------------------------------------------------------------------------
# pytesseract backend
# ---------------------------------------------------------------------------
def _run_tesseract(image_path: str) -> list[dict] | None:
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
    except Exception as exc:
        logger.warning("pytesseract/PIL unavailable: %s", exc)
        return None
    lang = env("OCR_LANG", "en") or "en"
    # Tesseract uses 3-letter codes; map the common short ones.
    tess_lang = {"en": "eng", "ch": "chi_sim", "ru": "rus"}.get(lang, lang)
    try:
        with Image.open(image_path) as img:
            data = pytesseract.image_to_data(
                img,
                lang=tess_lang,
                output_type=pytesseract.Output.DICT,
            )
    except pytesseract.TesseractNotFoundError as exc:
        logger.warning("Tesseract binary not found: %s", exc)
        return None
    except Exception as exc:
        # Missing language pack, bad image, etc. — degrade gracefully.
        if "eng" != tess_lang:
            try:
                with Image.open(image_path) as img:
                    data = pytesseract.image_to_data(
                        img, output_type=pytesseract.Output.DICT
                    )
            except Exception as exc2:
                logger.warning("pytesseract failed: %s", exc2)
                return None
        else:
            logger.warning("pytesseract failed: %s", exc)
            return None

    results: list[dict] = []
    n = len(data.get("text", []))
    for i in range(n):
        text = (data["text"][i] or "").strip()
        if not text:
            continue
        try:
            raw_conf = float(data["conf"][i])
        except (TypeError, ValueError):
            raw_conf = -1.0
        if raw_conf < 0:
            continue
        conf = round(raw_conf / 100.0, 4)
        bbox = [
            int(data["left"][i]),
            int(data["top"][i]),
            int(data["width"][i]),
            int(data["height"][i]),
        ]
        results.append({"text": text, "confidence": conf, "bbox": bbox})
    return results


# ---------------------------------------------------------------------------
# Public entrypoint
# ---------------------------------------------------------------------------
def run_ocr_image(image_path: str) -> list[dict]:
    """OCR a single image. Returns a list of {text, confidence, bbox:[x,y,w,h]}.

    Always returns a list — never raises. Records the active provider mode.
    """
    if has_module("paddleocr", "paddle"):
        res = _run_paddle(image_path)
        if res is not None:
            record(_PROVIDER, "real", f"paddleocr lang={env('OCR_LANG', 'en')}")
            return res
        # Paddle present but failed to init/run — fall through to tesseract.

    if has_module("pytesseract"):
        res = _run_tesseract(image_path)
        if res is not None:
            record(_PROVIDER, "fallback", "pytesseract image_to_data")
            return res
        record(_PROVIDER, "disabled", "tesseract binary/lang unavailable")
        return []

    record(_PROVIDER, "disabled", "no OCR dependency installed")
    return []


def run_ocr_bytes(data: bytes, lang: str = "rus+eng") -> str:
    """OCR raw image bytes → newline-joined text. Used by the single-image fraud path so
    on-screen text (casino UI, multipliers, promo) is extracted even when the vision LLM
    hallucinates or is down. Defaults to Russian+English (KZ fraud). Never raises.
    """
    if not data:
        return ""
    import os as _os
    import tempfile as _tmp

    fd, path = _tmp.mkstemp(suffix=".img", prefix="amw_ocr_")
    _os.close(fd)
    prev = _os.environ.get("OCR_LANG")
    try:
        with open(path, "wb") as fh:
            fh.write(data)
        if lang:
            _os.environ["OCR_LANG"] = lang
        items = run_ocr_image(path)
        return "\n".join(i.get("text", "") for i in items if i.get("text", "").strip())
    except Exception as exc:  # noqa: BLE001
        logger.warning("run_ocr_bytes failed: %s", exc)
        return ""
    finally:
        if prev is None:
            _os.environ.pop("OCR_LANG", None)
        else:
            _os.environ["OCR_LANG"] = prev
        try:
            _os.unlink(path)
        except OSError:
            pass

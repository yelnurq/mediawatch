"""Real object detection provider (Ultralytics YOLOv11).

Detects objects in a single image / video frame and maps both the standard
COCO classes and a set of custom fraud-relevant classes to the platform's
canonical evidence labels:

    money, weapon, qr_code, crypto_logo, bank_card, document, phone, face

Tiers:

1. **Ultralytics YOLO** (``ultralytics`` + a model file from ``YOLO_MODEL``,
   default ``yolo11n.pt``) — mode ``real``. The model is downloaded by
   ultralytics on first use if not present locally.
2. Nothing installed → empty list, mode ``disabled``.

The heavy dependency (``ultralytics``/``torch``/``opencv``) is imported lazily
inside functions and wrapped in try/except so the base image always boots. The
provider records its mode through :mod:`app.capabilities` and never raises.
"""
from __future__ import annotations

import logging
from typing import Any

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.providers.detection")

_PROVIDER = "detection"

# ---------------------------------------------------------------------------
# COCO class name  ->  canonical platform label.
# YOLOv11 ships with the 80-class COCO taxonomy. We surface only the classes
# that carry investigative signal and normalise their names.
# ---------------------------------------------------------------------------
_COCO_MAP: dict[str, str] = {
    "cell phone": "phone",
    "laptop": "document",
    "book": "document",
    "tv": "document",
    "person": "face",
}

# Custom / fine-tuned model class names (when the operator supplies a model
# trained on fraud imagery) are normalised through this map. Names are matched
# case-insensitively and with spaces/underscores treated equally.
_CUSTOM_MAP: dict[str, str] = {
    "money": "money",
    "cash": "money",
    "banknote": "money",
    "currency": "money",
    "weapon": "weapon",
    "gun": "weapon",
    "pistol": "weapon",
    "rifle": "weapon",
    "knife": "weapon",
    "qr": "qr_code",
    "qrcode": "qr_code",
    "qr code": "qr_code",
    "crypto": "crypto_logo",
    "crypto logo": "crypto_logo",
    "bitcoin": "crypto_logo",
    "ethereum": "crypto_logo",
    "usdt": "crypto_logo",
    "tether": "crypto_logo",
    "bank card": "bank_card",
    "credit card": "bank_card",
    "debit card": "bank_card",
    "card": "bank_card",
    "document": "document",
    "passport": "document",
    "id card": "document",
    "phone": "phone",
    "smartphone": "phone",
    "face": "face",
}


def mode() -> str:
    """Best detection mode available, without loading the model."""
    if has_module("ultralytics"):
        return "real"
    return "disabled"


def _norm(name: str) -> str:
    return str(name).strip().lower().replace("_", " ")


def _canonical_label(raw: str) -> str | None:
    """Map a raw model class name to a canonical platform label, or None."""
    n = _norm(raw)
    if n in _CUSTOM_MAP:
        return _CUSTOM_MAP[n]
    if n in _COCO_MAP:
        return _COCO_MAP[n]
    # Substring heuristics for fine-tuned models with verbose class names.
    for key, label in _CUSTOM_MAP.items():
        if key in n:
            return label
    return None


# ---------------------------------------------------------------------------
# Lazy model singleton
# ---------------------------------------------------------------------------
_model: Any = None
_model_failed = False


def _get_model() -> Any:
    """Build (once) and cache the YOLO model, or return None on failure."""
    global _model, _model_failed
    if _model is not None:
        return _model
    if _model_failed:
        return None
    try:
        from ultralytics import YOLO  # type: ignore
    except Exception as exc:  # ImportError or native/runtime errors
        _model_failed = True
        logger.warning("ultralytics unavailable: %s", exc)
        return None
    model_path = env("YOLO_MODEL", "yolo11n.pt") or "yolo11n.pt"
    try:
        _model = YOLO(model_path)
    except Exception as exc:
        _model_failed = True
        logger.warning("YOLO model load failed (%s): %s", model_path, exc)
        return None
    return _model


# ---------------------------------------------------------------------------
# Public entrypoint
# ---------------------------------------------------------------------------
def detect_objects_image(path: str) -> list[dict]:
    """Detect objects in a single image / frame.

    Returns a list of ``{label, confidence, bbox:[x, y, w, h]}`` where ``label``
    is one of the canonical platform labels. Always returns a list — never
    raises. Records the active provider mode.
    """
    if not has_module("ultralytics"):
        record(_PROVIDER, "disabled", "ultralytics not installed")
        return []

    model = _get_model()
    if model is None:
        record(_PROVIDER, "disabled", "YOLO model unavailable")
        return []

    try:
        conf_thresh = float(env("YOLO_CONF", "0.25") or "0.25")
    except ValueError:
        conf_thresh = 0.25

    try:
        predictions = model.predict(path, verbose=False, conf=conf_thresh)
    except Exception as exc:
        logger.warning("YOLO inference failed: %s", exc)
        record(_PROVIDER, "disabled", f"inference error: {exc}"[:120])
        return []

    results: list[dict] = []
    try:
        for res in predictions or []:
            names = getattr(res, "names", {}) or {}
            boxes = getattr(res, "boxes", None)
            if boxes is None:
                continue
            for box in boxes:
                try:
                    cls_id = int(box.cls[0])
                    conf = float(box.conf[0])
                    xyxy = box.xyxy[0]
                    x0 = float(xyxy[0])
                    y0 = float(xyxy[1])
                    x1 = float(xyxy[2])
                    y1 = float(xyxy[3])
                except (IndexError, TypeError, ValueError):
                    continue
                raw_name = names.get(cls_id, str(cls_id))
                label = _canonical_label(raw_name)
                if label is None:
                    continue
                bbox = [
                    int(round(x0)),
                    int(round(y0)),
                    int(round(x1 - x0)),
                    int(round(y1 - y0)),
                ]
                results.append(
                    {
                        "label": label,
                        "confidence": round(conf, 4),
                        "bbox": bbox,
                    }
                )
    except Exception as exc:
        logger.warning("YOLO result parsing failed: %s", exc)
        record(_PROVIDER, "disabled", f"parse error: {exc}"[:120])
        return []

    record(_PROVIDER, "real", f"yolo {env('YOLO_MODEL', 'yolo11n.pt')}")
    return results

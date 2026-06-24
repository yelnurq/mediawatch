"""Real face detection & embedding provider (InsightFace buffalo_l).

Detects faces in a single image / frame and returns the count plus a 512-d
embedding per face (suitable for cosine-similarity search). The model pack is
``buffalo_l`` (overridable via ``INSIGHTFACE_MODEL``).

Tiers:

1. **InsightFace** (``insightface`` + ``onnxruntime``) — mode ``real``. The
   model pack is auto-downloaded by insightface on first use.
2. Nothing installed → ``{"count": 0, "faces": [], "embeddings": []}``,
   mode ``disabled``.

The heavy deps are imported lazily inside functions and wrapped in try/except
so the base image always boots. Records its mode via :mod:`app.capabilities`
and never raises.
"""
from __future__ import annotations

import logging
from typing import Any

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.providers.faces")

_PROVIDER = "faces"


def mode() -> str:
    """Best face mode available, without loading the model."""
    if has_module("insightface", "onnxruntime"):
        return "real"
    return "disabled"


# ---------------------------------------------------------------------------
# Lazy analyzer singleton
# ---------------------------------------------------------------------------
_app: Any = None
_app_failed = False


def _get_app() -> Any:
    """Build (once) and cache the InsightFace FaceAnalysis app, or None."""
    global _app, _app_failed
    if _app is not None:
        return _app
    if _app_failed:
        return None
    try:
        from insightface.app import FaceAnalysis  # type: ignore
    except Exception as exc:
        _app_failed = True
        logger.warning("insightface unavailable: %s", exc)
        return None

    pack = env("INSIGHTFACE_MODEL", "buffalo_l") or "buffalo_l"
    # CPU by default; honour explicit GPU request via INSIGHTFACE_PROVIDERS.
    providers_raw = env("INSIGHTFACE_PROVIDERS", "CPUExecutionProvider")
    providers = [p.strip() for p in providers_raw.split(",") if p.strip()]
    try:
        analyzer = FaceAnalysis(name=pack, providers=providers)
        try:
            ctx_id = int(env("INSIGHTFACE_CTX_ID", "-1") or "-1")
        except ValueError:
            ctx_id = -1
        analyzer.prepare(ctx_id=ctx_id, det_size=(640, 640))
    except Exception as exc:
        _app_failed = True
        logger.warning("InsightFace init failed (pack=%s): %s", pack, exc)
        return None
    _app = analyzer
    return _app


def _empty() -> dict:
    return {"count": 0, "faces": [], "embeddings": []}


# ---------------------------------------------------------------------------
# Public entrypoint
# ---------------------------------------------------------------------------
def detect_faces(path: str) -> dict:
    """Detect faces in a single image / frame.

    Returns ``{count, faces: [{bbox:[x,y,w,h], det_score, embedding:[...]}],
    embeddings: [[...], ...]}``. Always returns a dict — never raises. Records
    the active provider mode.
    """
    if not has_module("insightface", "onnxruntime"):
        record(_PROVIDER, "disabled", "insightface/onnxruntime not installed")
        return _empty()

    analyzer = _get_app()
    if analyzer is None:
        record(_PROVIDER, "disabled", "InsightFace model unavailable")
        return _empty()

    try:
        import cv2  # type: ignore
    except Exception as exc:
        logger.warning("opencv unavailable: %s", exc)
        record(_PROVIDER, "disabled", "opencv not installed")
        return _empty()

    try:
        img = cv2.imread(path)
        if img is None:
            logger.warning("could not read image: %s", path)
            record(_PROVIDER, "real", f"insightface {env('INSIGHTFACE_MODEL', 'buffalo_l')}")
            return _empty()
        detected = analyzer.get(img)
    except Exception as exc:
        logger.warning("InsightFace inference failed: %s", exc)
        record(_PROVIDER, "disabled", f"inference error: {exc}"[:120])
        return _empty()

    faces: list[dict] = []
    embeddings: list[list[float]] = []
    for f in detected or []:
        try:
            bbox_raw = getattr(f, "bbox", None)
            if bbox_raw is None:
                continue
            x0, y0, x1, y1 = (float(v) for v in bbox_raw[:4])
            bbox = [
                int(round(x0)),
                int(round(y0)),
                int(round(x1 - x0)),
                int(round(y1 - y0)),
            ]
            det_score = float(getattr(f, "det_score", 0.0) or 0.0)
            emb_raw = getattr(f, "normed_embedding", None)
            if emb_raw is None:
                emb_raw = getattr(f, "embedding", None)
            embedding = (
                [float(v) for v in emb_raw] if emb_raw is not None else []
            )
        except (TypeError, ValueError, IndexError):
            continue
        faces.append(
            {"bbox": bbox, "det_score": round(det_score, 4), "embedding": embedding}
        )
        if embedding:
            embeddings.append(embedding)

    record(_PROVIDER, "real", f"insightface {env('INSIGHTFACE_MODEL', 'buffalo_l')}")
    return {"count": len(faces), "faces": faces, "embeddings": embeddings}

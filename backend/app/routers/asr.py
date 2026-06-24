"""HTTP surface for the ASR (speech-to-text) provider.

Self-prefixed under ``/asr``; the integrator mounts the router under ``/api``.
Endpoints degrade gracefully and never return HTTP 500 for a missing optional
dependency / model.
"""
from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.capabilities import env
from app.database import get_db
from app.providers import asr as asr_provider

logger = logging.getLogger("amw.routers.asr")

router = APIRouter(prefix="/asr", tags=["asr", "perception"])


class TranscribeRequest(BaseModel):
    media_path: str
    video_id: str | None = None
    persist: bool = True


@router.get("/status")
def status() -> dict:
    """Report whether real ASR is available."""
    current = asr_provider.mode()
    return {
        "provider": "asr-whisper",
        "mode": current,
        "engine": "faster-whisper / openai-whisper" if current == "real" else "none",
        "model": env("WHISPER_MODEL", "large-v3"),
        "device": env("WHISPER_DEVICE", "auto"),
    }


@router.post("/transcribe")
def transcribe(req: TranscribeRequest, db: Session = Depends(get_db)):
    """Transcribe a media file and optionally persist the transcript row."""
    if not req.media_path or not os.path.exists(req.media_path):
        return JSONResponse(
            status_code=400,
            content={
                "status": "error",
                "reason": f"media_path not found: {req.media_path}",
            },
        )

    result = asr_provider.transcribe(req.media_path)

    if result.get("mode") == "fallback":
        # Still 200 — graceful disabled/fallback semantics, not a server error.
        return {
            "status": "fallback",
            "reason": "no ASR engine installed or model unavailable",
            **result,
        }

    persisted_id = None
    if req.persist:
        persisted_id = _persist(db, req.video_id, result)

    return {"status": "ok", "transcript_id": persisted_id, **result}


def _persist(db: Session, video_id: str | None, result: dict) -> int | None:
    try:
        from app.models_perception import Transcript

        row = Transcript(
            video_id=video_id,
            engine=result.get("engine", ""),
            language=result.get("language", ""),
            transcript=result.get("transcript", ""),
            segments=result.get("segments", []),
            confidence=float(result.get("confidence", 0.0)),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id
    except Exception as exc:  # noqa: BLE001 - persistence must never 500 the call
        logger.warning("ASR transcript persistence failed: %s", exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None

"""System status & runtime configuration."""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.risk_engine import SEVERITY_BANDS, WEIGHTS
from app.security.auth import require_role
from app.settings_store import get_bool, set_setting

router = APIRouter(tags=["system"])


def _ping(fn) -> dict:
    t0 = time.perf_counter()
    try:
        fn()
        return {"status": "up", "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
    except Exception as exc:  # noqa: BLE001
        return {"status": "down", "error": str(exc)[:120]}


@router.get("/system/health")
def health(db: Session = Depends(get_db)):
    def pg():
        db.execute(text("SELECT 1"))

    def redis_ping():
        import redis

        redis.from_url(settings.redis_url, socket_connect_timeout=3).ping()

    def neo():
        from app.neo4j_client import is_available

        if not is_available():
            raise RuntimeError("unreachable")

    services = {
        "postgres": _ping(pg),
        "redis": _ping(redis_ping),
        "neo4j": _ping(neo),
        # Celery shares the Redis broker; if Redis is up the worker can reach it.
        "celery_broker": _ping(redis_ping),
    }
    overall = "operational" if all(s["status"] == "up" for s in services.values()) else "degraded"
    return {"overall": overall, "services": services, "version": settings.api_version}


@router.get("/system/llm-usage")
def llm_usage():
    """Расход токенов OpenAI за сегодня и дневной лимит."""
    from app import llm_budget

    used = llm_budget.tokens_today()
    budget = settings.openai_daily_token_budget
    return {
        "tokens_today": used,
        "daily_budget": budget,
        "remaining": max(0, budget - used),
        "used_pct": round(used / budget * 100, 1) if budget else 0,
        "cache": "redis" if llm_budget._r() else "disabled",
    }


@router.get("/system/ollama-status")
def ollama_status():
    """Local-model (Ollama) availability. PRIMARY inference routes here when reachable,
    with OpenAI as the automatic fallback. The OLLAMA_BASE_URL value is never exposed."""
    from app.providers import ollama

    return ollama.status()


@router.get("/system/capabilities")
def capabilities():
    """Which providers are running for REAL vs heuristic fallback.

    Touch every provider module so it self-registers its mode, then report.
    """
    from app.capabilities import report

    for mod in (
        "app.providers.asr", "app.providers.ocr", "app.providers.detection",
        "app.providers.faces", "app.providers.ner", "app.providers.geo",
        "app.providers.llm", "app.ml.risk_model", "app.graph_intel",
    ):
        try:
            __import__(mod)
        except Exception:  # noqa: BLE001
            pass
    return report()


@router.get("/system/config")
def get_config(db: Session = Depends(get_db)):
    return {
        "autocollect_enabled": get_bool(db, "autocollect_enabled", settings.autocollect_enabled),
        "autocollect_interval_seconds": settings.autocollect_interval_seconds,
        "autocollect_video_cap": settings.autocollect_video_cap,
        "risk_weights": WEIGHTS,
        "severity_bands": [{"threshold": t, "label": l} for t, l in SEVERITY_BANDS],
    }


class ConfigBody(BaseModel):
    autocollect_enabled: bool


@router.post("/system/config")
def update_config(
    body: ConfigBody,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
):
    set_setting(db, "autocollect_enabled", "true" if body.autocollect_enabled else "false")
    return {"autocollect_enabled": body.autocollect_enabled}


@router.get("/training/export")
def training_export(
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
):
    """WS-D — anonymized citizen-submission dataset (labelled by feedback) for future
    KZ fraud-model fine-tuning. Contains ONLY salted user hashes, never raw user_ids."""
    from app.models import Case, CitizenRequest, Video

    rows = (
        db.query(CitizenRequest)
        .order_by(CitizenRequest.created_at.desc())
        .limit(10000)
        .all()
    )

    # Expert-labeled batch-imported cases (operator suspicious-video lists) — high-value
    # labeled training data. The human label rides along in Case.review_notes ("expert_brand:").
    def _brands(c):
        out = []
        for o in (c.detected_objects or []):
            lbl = o.get("label") if isinstance(o, dict) else o
            if lbl and str(lbl).startswith("Бренд:"):
                out.append(str(lbl).split(":", 1)[1].strip())
        return out

    def _ocr(c):
        return " ".join((x.get("text") if isinstance(x, dict) else str(x)) or ""
                        for x in (c.ocr_evidence or []))[:600]

    labeled = (
        db.query(Case, Video).join(Video, Video.id == Case.video_id)
        .filter(Case.review_notes.like("expert_brand:%"))
        .order_by(Case.created_at.desc()).limit(2000).all()
    )
    labeled_cases = [
        {
            "case_id": c.id,
            "expert_brand": (c.review_notes or "").split(":", 1)[1].strip(),
            "platform": v.platform, "url": v.url,
            "risk_score": c.risk_score, "category": c.category, "severity": c.severity,
            "detected_brands": _brands(c),
            "transcript": (v.transcript or "")[:1000],
            "ocr_text": _ocr(c),
            "created_at": c.created_at.isoformat() if c.created_at else None,
        }
        for c, v in labeled
    ]
    return {
        "count": len(rows),
        "dataset": [
            {
                "user_hash": r.user_hash,
                "request_type": r.request_type,
                "case_id": r.case_id,
                "risk_score": r.risk_score,
                "category": r.category,
                "feedback": r.feedback,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
        "labeled_cases_count": len(labeled_cases),
        "labeled_cases": labeled_cases,
    }

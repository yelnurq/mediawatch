"""Detection analytics — channel contribution, verdict funnel, throughput."""
from __future__ import annotations

from collections import Counter, defaultdict

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ActivityEvent, Case, Source, Video

router = APIRouter(tags=["analytics"])


@router.get("/analytics")
def analytics(db: Session = Depends(get_db)):
    cases = db.query(Case).all()
    n = len(cases) or 1

    # Average channel contribution
    channels = {
        "Speech": sum(c.risk_speech for c in cases) / n,
        "OCR": sum(c.risk_ocr for c in cases) / n,
        "Visual": sum(c.risk_visual for c in cases) / n,
        "Metadata": sum(c.risk_metadata for c in cases) / n,
        "Network": sum(c.risk_network for c in cases) / n,
    }
    channel_avg = [{"channel": k, "value": round(v, 1)} for k, v in channels.items()]

    # Verdict funnel
    verdicts = Counter(c.analyst_verdict for c in cases)
    funnel = [
        {"stage": "Ingested", "count": db.query(Video).count()},
        {"stage": "Cases", "count": len(cases)},
        {"stage": "High risk", "count": sum(1 for c in cases if c.risk_score >= 70)},
        {"stage": "Reviewed", "count": sum(v for k, v in verdicts.items() if k != "unreviewed")},
        {"stage": "Confirmed", "count": verdicts.get("confirmed", 0)},
        {"stage": "Escalated", "count": verdicts.get("escalated", 0)},
    ]

    # Category × severity matrix
    matrix: dict[str, Counter] = defaultdict(Counter)
    for c in cases:
        matrix[c.category][c.severity] += 1
    category_severity = [
        {"category": cat, **{sev: cnt for sev, cnt in sevs.items()}}
        for cat, sevs in matrix.items()
    ]

    # Source throughput
    throughput = [
        {"platform": s.platform, "name": s.name, "collected": s.collected, "flagged": s.flagged}
        for s in db.query(Source).order_by(Source.collected.desc()).all()
    ]

    # Confidence vs risk scatter (sampled)
    scatter = [
        {"risk": c.risk_score, "confidence": c.confidence, "category": c.category}
        for c in cases[:120]
    ]

    return {
        "channel_avg": channel_avg,
        "verdict_funnel": funnel,
        "verdict_breakdown": [{"verdict": k, "count": v} for k, v in verdicts.items()],
        "category_severity": category_severity,
        "source_throughput": throughput,
        "scatter": scatter,
        "kpis": {
            "avg_risk": round(sum(c.risk_score for c in cases) / n, 1),
            "avg_confidence": round(sum(c.confidence for c in cases) / n, 1),
            "review_rate": round(sum(1 for c in cases if c.analyst_verdict != "unreviewed") / n * 100, 1),
            "ingest_events": db.query(ActivityEvent).filter(ActivityEvent.kind == "ingest").count(),
        },
    }

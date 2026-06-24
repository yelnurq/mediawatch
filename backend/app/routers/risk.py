"""HTTP surface for the hybrid (rule + ML) risk engine.

Self-prefixed under ``/risk``; the integrator mounts the router under ``/api``.
Endpoints degrade gracefully and never return HTTP 500 for a missing optional
dependency / model — they return ``{status: disabled, reason: ...}`` instead.

Endpoints:
    POST /risk/train            -> (re)train the ML layer from existing cases
    GET  /risk/model-info       -> describe the persisted model + available libs
    POST /risk/score/{case_id}  -> compute & persist a hybrid score for a case
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capabilities import has_module
from app.database import get_db
from app.ml import risk_model
from app.security.auth import require_role

logger = logging.getLogger("amw.routers.risk")

router = APIRouter(prefix="/risk", tags=["risk", "ml"])


# ---------------------------------------------------------------------------
# Model info
# ---------------------------------------------------------------------------
@router.get("/model-info")
def model_info() -> dict:
    """Describe the persisted model and which ML libraries are available."""
    info = risk_model.model_info()
    info.setdefault("provider", "risk-ml")
    return info


# ---------------------------------------------------------------------------
# Train
# ---------------------------------------------------------------------------
@router.post("/train")
def train(
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
):
    """(Re)train the ML layer over the existing labelled cases.

    Returns 200 with a status describing the outcome. When the required
    libraries are missing or there is not enough labelled data, the response
    carries ``status != trained`` (never a 500).
    """
    if not (has_module("lightgbm") or has_module("sklearn")) or not has_module("joblib"):
        return JSONResponse(
            status_code=200,
            content={
                "status": "disabled",
                "reason": "training requires joblib and one of lightgbm / scikit-learn",
                "provider": "risk-ml",
            },
        )
    try:
        result = risk_model.train(db)
    except Exception as exc:  # pragma: no cover - defensive, never 500
        logger.exception("risk training failed")
        return JSONResponse(
            status_code=200,
            content={"status": "error", "reason": str(exc), "provider": "risk-ml"},
        )
    result.setdefault("provider", "risk-ml")
    return result


# ---------------------------------------------------------------------------
# Score a single case
# ---------------------------------------------------------------------------
def _build_case_ctx(db: Session, case) -> dict:
    """Assemble the prediction context for a persisted case (mirrors the
    training-time context builder)."""
    return risk_model._ctx_from_case_row(db, case)


@router.post("/score/{case_id}")
def score_case(case_id: str, db: Session = Depends(get_db)):
    """Compute the hybrid risk score for a case and persist a RiskScore row.

    Always returns 200 with the rule/ml/final scores. When no model is trained,
    the ML layer transparently uses a deterministic heuristic (``mode`` reflects
    this), so the endpoint still returns a usable score.
    """
    from app.models import Case  # lazy

    case = db.get(Case, case_id)
    if case is None:
        return JSONResponse(
            status_code=404,
            content={"status": "not_found", "reason": f"case {case_id} not found"},
        )

    try:
        ctx = _build_case_ctx(db, case)
        prediction = risk_model.predict(ctx)
        rule_score = float(getattr(case, "risk_score", 0.0) or 0.0)
        ml_score = float(prediction.get("ml_score", 0.0))
        final = risk_model.hybrid_score(rule_score, ml_score)
    except Exception as exc:  # pragma: no cover - never 500
        logger.exception("risk scoring failed for %s", case_id)
        return JSONResponse(
            status_code=200,
            content={"status": "error", "reason": str(exc), "case_id": case_id},
        )

    factors = prediction.get("contributing_factors", [])
    model_version = prediction.get("model_version") or ""

    persisted = False
    try:
        from app.models_ml import RiskScore  # lazy

        row = RiskScore(
            case_id=case_id,
            rule_score=rule_score,
            ml_score=ml_score,
            final_score=final,
            factors=factors,
            model_version=str(model_version),
        )
        db.add(row)
        db.commit()
        persisted = True
    except Exception as exc:  # pragma: no cover - DB issue should not 500
        db.rollback()
        logger.warning("could not persist RiskScore for %s: %s", case_id, exc)

    return {
        "status": "ok",
        "case_id": case_id,
        "rule_score": round(rule_score, 2),
        "ml_score": round(ml_score, 2),
        "final_score": final,
        "contributing_factors": factors,
        "mode": prediction.get("mode"),
        "backend": prediction.get("backend"),
        "model_version": model_version,
        "persisted": persisted,
    }


@router.get("/history/{case_id}")
def history(case_id: str, db: Session = Depends(get_db)):
    """Return persisted scoring history for a case (most recent first)."""
    try:
        from app.models_ml import RiskScore  # lazy

        rows = db.execute(
            select(RiskScore)
            .where(RiskScore.case_id == case_id)
            .order_by(RiskScore.created_at.desc())
            .limit(50)
        ).scalars().all()
    except Exception as exc:  # pragma: no cover
        logger.warning("history query failed for %s: %s", case_id, exc)
        return {"status": "error", "reason": str(exc), "case_id": case_id, "history": []}

    return {
        "status": "ok",
        "case_id": case_id,
        "history": [
            {
                "id": r.id,
                "rule_score": r.rule_score,
                "ml_score": r.ml_score,
                "final_score": r.final_score,
                "factors": r.factors,
                "model_version": r.model_version,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


@router.post("/recompute-network")
def recompute_network(
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
):
    """§11 — пересчитать сетевой риск-канал из реального графа и обновить итоговый
    риск всех кейсов (идемпотентно, контентная оценка сохраняется)."""
    try:
        from app.risk_network import recompute_all

        return {"status": "ok", **recompute_all(db)}
    except Exception as exc:  # noqa: BLE001 — never 500
        logger.exception("network recompute failed")
        return {"status": "error", "reason": str(exc)}

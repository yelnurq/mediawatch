"""Detection pattern / indicator catalog with live match counts."""
from __future__ import annotations

from collections import Counter

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Case
from app.patterns import PATTERNS

router = APIRouter(tags=["patterns"])


@router.get("/patterns")
def list_patterns(db: Session = Depends(get_db)):
    counter: Counter = Counter()
    total_cases = db.query(Case).count()
    for (indicators,) in db.query(Case.indicators).all():
        for ind in indicators or []:
            counter[ind.get("id")] += 1

    items = []
    for p in PATTERNS:
        items.append(
            {
                **p,
                "matches": counter.get(p["id"], 0),
                "coverage_pct": round(counter.get(p["id"], 0) / total_cases * 100, 1) if total_cases else 0,
            }
        )
    items.sort(key=lambda x: x["matches"], reverse=True)
    return {"items": items, "total_cases": total_cases}

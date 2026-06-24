"""Detection pattern / indicator catalog with live match counts."""
from __future__ import annotations

import re
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Case
from app.patterns import all_patterns, load_custom_patterns, save_custom_patterns
from app.security.auth import require_role

router = APIRouter(tags=["patterns"])

CATEGORIES = {"Investment Fraud", "Pyramid Scheme", "Illegal Gambling", "Crypto Scam", "Giveaway Scam", "No Fraud"}
CHANNELS = {"speech", "ocr", "visual", "metadata", "network"}
SEVERITIES = {"critical", "high", "medium", "low"}


class PatternIn(BaseModel):
    name: str = Field(min_length=2, max_length=140)
    category: str = "Investment Fraud"
    channel: str = "speech"
    severity: str = "medium"
    description: str = ""
    phrases: list[str] | str

    @field_validator("phrases")
    @classmethod
    def _phrases(cls, v):
        if isinstance(v, str):
            parts = [p.strip() for p in re.split(r"[,;\n]", v) if p.strip()]
        else:
            parts = [str(p).strip() for p in v if str(p).strip()]
        if not parts:
            raise ValueError("phrases required")
        return parts[:50]


def _slug(value: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
    return out or "custom_pattern"


def _with_counts(patterns: list[dict], db: Session) -> dict:
    counter: Counter = Counter()
    total_cases = db.query(Case).count()
    for (indicators,) in db.query(Case.indicators).all():
        for ind in indicators or []:
            counter[ind.get("id")] += 1

    items = []
    for p in patterns:
        matches = counter.get(p["id"], 0)
        items.append(
            {
                **p,
                "matches": matches,
                "coverage_pct": round(matches / total_cases * 100, 1) if total_cases else 0,
            }
        )
    items.sort(key=lambda x: (x["matches"], 1 if x.get("custom") else 0), reverse=True)
    return {"items": items, "total_cases": total_cases}


@router.get("/patterns")
def list_patterns(db: Session = Depends(get_db)):
    return _with_counts(all_patterns(), db)


@router.post("/patterns")
def create_pattern(
    body: PatternIn,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    category = body.category if body.category in CATEGORIES else "Investment Fraud"
    channel = body.channel if body.channel in CHANNELS else "speech"
    severity = body.severity if body.severity in SEVERITIES else "medium"
    existing_ids = {p["id"] for p in all_patterns()}
    base = f"custom_{_slug(body.name)}"
    pid = base
    i = 2
    while pid in existing_ids:
        pid = f"{base}_{i}"
        i += 1

    pattern = {
        "id": pid,
        "name": body.name.strip(),
        "category": category,
        "channel": channel,
        "severity": severity,
        "description": body.description.strip(),
        "phrases": body.phrases,
        "custom": True,
        "created_by": user.get("email", "system"),
    }
    custom = load_custom_patterns()
    custom.append(pattern)
    try:
        save_custom_patterns(custom)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Could not save pattern: {exc}") from exc
    return _with_counts([pattern], db)["items"][0]

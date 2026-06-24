"""Geographic Intelligence."""
from __future__ import annotations

from collections import defaultdict

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Case

router = APIRouter(tags=["geo"])


@router.get("/geo")
def geo(db: Session = Depends(get_db)):
    cases = db.query(Case).all()

    by_city: dict[str, dict] = {}
    by_country: dict[str, dict] = defaultdict(lambda: {"count": 0, "risk_sum": 0.0})

    for c in cases:
        if not c.city:
            continue
        city = by_city.setdefault(
            c.city,
            {"city": c.city, "country": c.country, "lat": c.latitude, "lng": c.longitude,
             "count": 0, "risk_sum": 0.0, "critical": 0},
        )
        city["count"] += 1
        city["risk_sum"] += c.risk_score
        if c.severity == "critical":
            city["critical"] += 1

        ctry = by_country[c.country]
        ctry["count"] += 1
        ctry["risk_sum"] += c.risk_score

    cities = []
    for v in by_city.values():
        v["avg_risk"] = round(v["risk_sum"] / v["count"], 1) if v["count"] else 0
        v.pop("risk_sum")
        cities.append(v)
    cities.sort(key=lambda x: x["count"], reverse=True)

    countries = []
    for name, v in by_country.items():
        countries.append(
            {"country": name, "count": v["count"],
             "avg_risk": round(v["risk_sum"] / v["count"], 1) if v["count"] else 0}
        )
    countries.sort(key=lambda x: x["count"], reverse=True)

    # Heatmap points (each case → weighted point)
    heatmap = [
        {"lat": c.latitude, "lng": c.longitude, "weight": round(c.risk_score / 100, 2)}
        for c in cases if c.city
    ]

    return {"cities": cities, "countries": countries, "heatmap": heatmap}

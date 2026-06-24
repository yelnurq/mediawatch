"""Executive dashboard — KPIs, charts and widgets."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, Campaign, Case, Entity, Video

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db)):
    total_videos = db.query(Video).count()
    cases = db.query(Case).all()
    high_risk = sum(1 for c in cases if c.risk_score >= 70)
    critical = sum(1 for c in cases if c.severity == "critical")
    active = sum(1 for c in cases if c.status in ("open", "in_review", "escalated"))
    networks = db.query(Campaign).count()
    accounts = db.query(Account).count()
    suspicious_accounts = db.query(Account).filter(Account.avg_risk >= 60).count()
    entities = db.query(Entity).count()
    reach = db.query(func.coalesce(func.sum(Video.views), 0)).scalar() or 0

    kpis = [
        {"key": "videos", "label": "Videos Analyzed", "value": total_videos, "delta": 12.4, "icon": "video"},
        {"key": "high_risk", "label": "High Risk Cases", "value": high_risk, "delta": 8.1, "icon": "alert"},
        {"key": "critical", "label": "Critical Cases", "value": critical, "delta": 4.6, "icon": "flame"},
        {"key": "active", "label": "Active Investigations", "value": active, "delta": -2.3, "icon": "search"},
        {"key": "networks", "label": "Fraud Networks", "value": networks, "delta": 1.0, "icon": "network"},
        {"key": "accounts", "label": "Suspicious Accounts", "value": suspicious_accounts, "delta": 6.7, "icon": "user"},
        {"key": "entities", "label": "Extracted Entities", "value": entities, "delta": 15.2, "icon": "link"},
        {"key": "reach", "label": "Estimated Reach", "value": int(reach), "delta": 21.9, "icon": "globe", "format": "compact"},
    ]

    # ---- Threat trend (cases per day, last 30d) -----------------------
    by_day_total: dict[str, int] = defaultdict(int)
    by_day_high: dict[str, int] = defaultdict(int)
    for c in cases:
        d = c.created_at.date().isoformat()
        by_day_total[d] += 1
        if c.risk_score >= 70:
            by_day_high[d] += 1
    if cases:
        start = min(c.created_at.date() for c in cases)
        end = max(c.created_at.date() for c in cases)
        threat_trend = []
        cur = start
        while cur <= end:
            key = cur.isoformat()
            threat_trend.append(
                {"date": key, "cases": by_day_total.get(key, 0), "high_risk": by_day_high.get(key, 0)}
            )
            cur += timedelta(days=1)
        threat_trend = threat_trend[-30:]
    else:
        threat_trend = []

    # ---- Fraud categories --------------------------------------------
    cat_counter = Counter(c.category for c in cases)
    fraud_categories = [{"category": k, "count": v} for k, v in cat_counter.most_common()]

    # ---- Risk distribution -------------------------------------------
    bands = {"Критический (85-100)": 0, "Высокий (70-84)": 0, "Средний (45-69)": 0, "Низкий (0-44)": 0}
    for c in cases:
        if c.risk_score >= 85:
            bands["Критический (85-100)"] += 1
        elif c.risk_score >= 70:
            bands["Высокий (70-84)"] += 1
        elif c.risk_score >= 45:
            bands["Средний (45-69)"] += 1
        else:
            bands["Низкий (0-44)"] += 1
    risk_distribution = [{"band": k, "count": v} for k, v in bands.items()]

    # ---- Daily activity (videos analyzed per day) ---------------------
    vid_by_day: dict[str, int] = defaultdict(int)
    for v in db.query(Video).all():
        vid_by_day[v.publish_date.date().isoformat()] += 1
    daily_activity = sorted(
        [{"date": k, "videos": v} for k, v in vid_by_day.items()], key=lambda x: x["date"]
    )[-14:]

    # ---- Widgets ------------------------------------------------------
    critical_alerts = [
        _case_card(c, db) for c in sorted(cases, key=lambda x: x.risk_score, reverse=True)
        if c.severity == "critical"
    ][:6]
    recent_cases = [
        _case_card(c, db) for c in sorted(cases, key=lambda x: x.created_at, reverse=True)
    ][:6]
    top_accounts = [
        {
            "id": a.id, "username": a.username, "platform": a.platform,
            "avg_risk": a.avg_risk, "followers": a.followers,
        }
        for a in db.query(Account).order_by(Account.avg_risk.desc()).limit(6).all()
    ]
    emerging = [
        {
            "id": c.id, "name": c.name, "category": c.category, "risk": c.risk,
            "reach": c.estimated_reach,
        }
        for c in db.query(Campaign).order_by(Campaign.risk.desc()).limit(5).all()
    ]

    return {
        "kpis": kpis,
        "charts": {
            "threat_trend": threat_trend,
            "fraud_categories": fraud_categories,
            "risk_distribution": risk_distribution,
            "daily_activity": daily_activity,
        },
        "widgets": {
            "critical_alerts": critical_alerts,
            "recent_cases": recent_cases,
            "emerging_threats": emerging,
            "top_risk_accounts": top_accounts,
        },
    }


def _case_card(c: Case, db: Session) -> dict:
    video = db.get(Video, c.video_id)
    return {
        "id": c.id,
        "title": video.title if video else "",
        "risk_score": c.risk_score,
        "category": c.category,
        "severity": c.severity,
        "platform": video.platform if video else "",
        "views": video.views if video else 0,
        "status": c.status,
        "created_at": c.created_at.isoformat(),
    }

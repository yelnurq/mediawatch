"""Threat Intelligence Center."""
from __future__ import annotations

import re
from collections import Counter
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Campaign, Case, Video

router = APIRouter(tags=["threats"])

STOPWORDS = set(
    "the a an and or to your you our for of in on is are with now this that get will can be it i my we us".split()
)


@router.get("/threats")
def threats(db: Session = Depends(get_db)):
    cases = db.query(Case).all()
    videos = {v.id: v for v in db.query(Video).all()}

    # Split into recent (<=14d) vs prior window to compute growth.
    if cases:
        latest = max(c.created_at for c in cases)
    else:
        latest = None
    recent_cutoff = latest - timedelta(days=14) if latest else None

    cat_recent: Counter = Counter()
    cat_prior: Counter = Counter()
    for c in cases:
        if recent_cutoff and c.created_at >= recent_cutoff:
            cat_recent[c.category] += 1
        else:
            cat_prior[c.category] += 1

    emerging = []
    for cat in set(cat_recent) | set(cat_prior):
        r, p = cat_recent[cat], cat_prior[cat]
        growth = ((r - p) / p * 100) if p else (r * 100.0)
        emerging.append(
            {
                "category": cat,
                "recent": r,
                "prior": p,
                "growth_pct": round(growth, 1),
                "summary": _threat_summary(cat, r, growth),
            }
        )
    emerging.sort(key=lambda x: x["growth_pct"], reverse=True)

    # New campaigns (recently first seen)
    campaigns = db.query(Campaign).order_by(Campaign.first_seen.desc()).all()
    new_campaigns = [
        {
            "id": c.id, "name": c.name, "category": c.category, "risk": c.risk,
            "reach": c.estimated_reach, "first_seen": c.first_seen.isoformat(),
            "explanation": c.explanation,
        }
        for c in campaigns[:5]
    ]

    # Trending keywords from recent transcripts
    word_counter: Counter = Counter()
    for c in cases:
        if recent_cutoff and c.created_at < recent_cutoff:
            continue
        v = videos.get(c.video_id)
        if not v:
            continue
        for w in re.findall(r"[a-zA-Z]{4,}", v.transcript.lower()):
            if w not in STOPWORDS:
                word_counter[w] += 1
    trending = [{"keyword": w, "count": n} for w, n in word_counter.most_common(18)]

    # Rapidly growing threats = top campaigns by risk*reach
    rapid = sorted(
        campaigns, key=lambda c: c.risk * (c.estimated_reach ** 0.4), reverse=True
    )[:5]
    rapid_threats = [
        {"id": c.id, "name": c.name, "category": c.category, "risk": c.risk, "reach": c.estimated_reach}
        for c in rapid
    ]

    return {
        "emerging_scams": emerging,
        "new_campaigns": new_campaigns,
        "trending_keywords": trending,
        "rapidly_growing": rapid_threats,
    }


_CATEGORY_RU = {
    "Investment Fraud": "Инвестиционное мошенничество",
    "Pyramid Scheme": "Финансовая пирамида",
    "Illegal Gambling": "Нелегальный гэмблинг",
    "Crypto Scam": "Криптомошенничество",
    "Giveaway Scam": "Мошеннические розыгрыши",
}


def _threat_summary(category: str, recent: int, growth: float) -> str:
    trend = "резко растёт" if growth > 50 else "растёт" if growth > 0 else "снижается"
    cat_ru = _CATEGORY_RU.get(category, category)
    return (
        f"Активность категории «{cat_ru}» {trend} ({growth:+.0f}% к предыдущему периоду), "
        f"новых кейсов: {recent}. Операторы повторно используют креативы и ротируют off-platform "
        f"контактные каналы, уходя от блокировок. Рекомендуется проактивный мониторинг связанных "
        f"сущностей и аккаунтов."
    )

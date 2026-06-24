"""Watchlist alerting engine.

Evaluates a freshly created case against the analyst watchlists and raises
``Alert`` rows for matches. Shared by the seed generator and the live ingestion
worker so collection autonomously lights up the notifications centre.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.models import Alert, Case, Watchlist

# Default watchlist shipped with the platform.
DEFAULT_WATCHLIST = [
    ("wl_000", "guaranteed", "keyword", "critical", "Guaranteed-return language"),
    ("wl_001", "aviator", "keyword", "high", "Crash-game predictor brand"),
    ("wl_002", "casino", "keyword", "high", "Unlicensed casino mention"),
    ("wl_003", "airdrop", "keyword", "high", "Crypto airdrop bait"),
    ("wl_004", "verify your wallet", "keyword", "critical", "Wallet-drainer phrasing"),
    ("wl_005", "Crypto Scam", "category", "critical", "Entire crypto-scam category"),
    ("wl_006", "0x9f8b2c1d4e6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c", "wallet", "critical", "Known drainer wallet"),
]


def match_watchlists(
    db: Session, *, transcript: str, entity_values: list[str], category: str
) -> list[Watchlist]:
    text = transcript.lower()
    ev = [e.lower() for e in entity_values]
    out: list[Watchlist] = []
    for wl in db.query(Watchlist).filter(Watchlist.enabled.is_(True)).all():
        term = wl.term.lower()
        hit = False
        if wl.type == "category":
            hit = term == category.lower()
        elif wl.type in ("wallet", "telegram", "domain"):
            hit = any(term in v for v in ev)
        else:  # keyword
            hit = term in text or any(term in v for v in ev)
        if hit:
            out.append(wl)
    return out


def evaluate(
    db: Session,
    case: Case,
    *,
    transcript: str,
    entity_values: list[str],
    mark_read: bool = False,
    min_risk: float = 78.0,
    when: datetime | None = None,
) -> list[Alert]:
    """Create alerts for watchlist matches on a (already-flushed) case."""
    if case.risk_score < min_risk:
        return []
    matched = match_watchlists(
        db, transcript=transcript, entity_values=entity_values, category=case.category
    )
    created: list[Alert] = []
    for wl in matched:
        wl.hits += 1
        alert = Alert(
            case_id=case.id,
            watchlist_id=wl.id,
            title=f"Срабатывание списка наблюдения: {wl.term}",
            detail=f"Кейс {case.id} (категория {case.category}, риск {case.risk_score}) "
                   f"совпал с термином списка наблюдения «{wl.term}».",
            severity=wl.severity,
            is_read=mark_read,
            created_at=when or datetime.utcnow(),
        )
        db.add(alert)
        created.append(alert)
    return created

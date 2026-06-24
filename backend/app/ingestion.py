"""Continuous-collection engine.

Simulates the platform crawlers that pull fresh videos from Instagram / TikTok /
YouTube / Telegram, run them through the AI pipeline, and spin up new cases in
real time. Used both by the manual `/api/ingest/run` endpoint and the Celery
beat schedule for autonomous "always-on" collection.

New videos reuse the *existing* entity pool so freshly ingested cases connect
into the same fraud networks — the investigation graph keeps growing.
"""
from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta

from sqlalchemy import func

from app.alerting import evaluate as evaluate_alerts
from app.config import settings
from app.database import SessionLocal
from app.models import Account, ActivityEvent, Campaign, Case, Entity, CaseEntity, Source, Video
from app.pipeline import analyze
from app.seed import CATEGORIES, CATEGORY_TEMPLATES, CITIES
from app.settings_store import get_bool

logger = logging.getLogger("amw.ingest")


def _next_index(db, model, prefix: str, width: int) -> int:
    rows = db.query(model.id).filter(model.id.like(f"{prefix}%")).all()
    mx = -1
    for (rid,) in rows:
        try:
            mx = max(mx, int(rid.replace(prefix, "")))
        except ValueError:
            continue
    return mx + 1


def collect(n: int = 2, source_id: str | None = None, actor: str = "auto-collector") -> dict:
    """Ingest ``n`` new videos, generate cases, and return a summary."""
    db = SessionLocal()
    try:
        if actor == "auto-collector" and not get_bool(db, "autocollect_enabled", settings.autocollect_enabled):
            return {"status": "disabled"}

        total_videos = db.query(Video).count()
        if total_videos >= settings.autocollect_video_cap and actor == "auto-collector":
            return {"status": "capped", "videos": total_videos}

        entity_pool: dict[str, list[Entity]] = {}
        for ent in db.query(Entity).all():
            entity_pool.setdefault(ent.type, []).append(ent)
        accounts = db.query(Account).all()
        if not accounts or not entity_pool:
            return {"status": "not_ready"}

        sources = db.query(Source).filter(Source.status == "active").all()
        now = datetime.utcnow()
        rnd = random.Random()  # non-deterministic: these are "new" discoveries

        vidx = _next_index(db, Video, "vid_", 3)
        cidx = db.query(Case).count()

        created: list[str] = []
        for k in range(n):
            source = (
                db.get(Source, source_id)
                if source_id
                else (rnd.choice(sources) if sources else None)
            )
            account = rnd.choice(accounts)
            category = rnd.choice(CATEGORIES)
            template = rnd.choice(CATEGORY_TEMPLATES[category])
            city, country, lat, lng = rnd.choice(CITIES)

            tg = rnd.choice(entity_pool.get("telegram", [None]))
            web = rnd.choice(entity_pool.get("website", [None]))
            wallet = rnd.choice(entity_pool.get("wallet", [None]))
            phone = rnd.choice(entity_pool.get("phone", [None]))
            email = rnd.choice(entity_pool.get("email", [None]))
            transcript = template.format(
                tg=tg.value if tg else "@channel",
                web=web.value if web else "site.io",
                wallet=wallet.value if wallet else "0x0",
                phone=phone.value if phone else "+0",
                email=email.value if email else "a@b.c",
            )

            views = rnd.choice([4200, 26000, 88000, 310000, 720000, 1900000])
            vid_id = f"vid_{vidx + k:03d}"
            video = Video(
                id=vid_id,
                title=f"{category}: {transcript.split('.')[0][:70]}",
                platform=source.platform if source else account.platform,
                url=f"https://collect/{vid_id}",
                thumbnail_color=rnd.choice(["#1f2937", "#312e81", "#7f1d1d", "#064e3b", "#78350f"]),
                duration_seconds=rnd.randint(18, 95),
                views=views,
                likes=int(views * rnd.uniform(0.01, 0.08)),
                shares=int(views * rnd.uniform(0.001, 0.02)),
                publish_date=now - timedelta(hours=rnd.randint(0, 6)),
                transcript=transcript,
                analysis_status="analyzed",
                account_id=account.id,
                campaign_id=None,
                source_id=source.id if source else None,
            )
            db.add(video)
            db.flush()

            result = analyze(
                {
                    "id": vid_id, "title": video.title, "transcript": transcript,
                    "duration_seconds": video.duration_seconds, "views": views,
                    "author": account.username,
                },
                network_signal=rnd.uniform(40, 92),
            )
            case_id = f"CASE-2026-{cidx + k:04d}"
            case = Case(
                id=case_id, video_id=vid_id, risk_score=result.risk_score,
                confidence=result.confidence, category=result.category, status="open",
                priority=result.priority, severity=result.severity, summary=result.summary,
                verdict=result.verdict, risk_speech=result.breakdown["speech"],
                risk_audio=result.breakdown.get("audio", 0.0),
                risk_ocr=result.breakdown["ocr"], risk_visual=result.breakdown["visual"],
                risk_metadata=result.breakdown["metadata"], risk_network=result.breakdown["network"],
                timeline=result.timeline, ocr_evidence=result.ocr_evidence,
                detected_objects=result.detected_objects, risk_factors=result.risk_factors,
                recommendations=result.recommendations, subtitles=result.subtitles,
                audio_markers=result.audio_markers, indicators=result.indicators,
                city=city, country=country, latitude=lat, longitude=lng,
                analyst_verdict="unreviewed", source_id=source.id if source else None,
                created_at=now - timedelta(minutes=rnd.randint(0, 30)),
            )
            db.add(case)
            db.flush()

            entity_values = []
            for ent in (tg, web, wallet, phone, email):
                if ent and ent.value in transcript:
                    db.add(CaseEntity(case_id=case_id, entity_id=ent.id,
                                      timestamp_seconds=rnd.randint(4, video.duration_seconds)))
                    entity_values.append(ent.value)

            # Watchlist alerting (unread → lights up the notification centre).
            alerts = evaluate_alerts(db, case, transcript=transcript,
                                     entity_values=entity_values, mark_read=False, when=now)
            for al in alerts:
                db.add(ActivityEvent(kind="alert", actor="watchlist", case_id=case_id,
                                     message=al.title + " — " + al.detail, meta={}, created_at=now))

            if source:
                source.collected += 1
                source.flagged += 1 if result.risk_score >= 70 else 0
                source.last_run = now

            db.add(ActivityEvent(
                kind="ingest", actor=actor, case_id=case_id,
                message=f"Собрано видео ({category}) с платформы {source.platform if source else 'unknown'} "
                        f"(@{account.username}) → {case_id}, риск {result.risk_score}",
                meta={"risk": result.risk_score, "category": result.category,
                      "platform": source.platform if source else account.platform},
            ))
            created.append(case_id)

        db.commit()
        logger.info("Ingested %d new cases: %s", len(created), created)
        return {"status": "ok", "created": created, "count": len(created),
                "total_videos": db.query(Video).count()}
    finally:
        db.close()

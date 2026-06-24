"""Celery tasks — background AI analysis jobs.

These wrap the synchronous pipeline so that, in a production deployment, video
ingestion would enqueue ``analyze_video`` and the worker fleet would process the
heavy ML stages off the request path.
"""
from __future__ import annotations

import logging

from app.celery_app import celery
from app.database import SessionLocal
from app.models import Case, Video
from app.pipeline import analyze

logger = logging.getLogger("amw.tasks")


@celery.task(name="app.tasks.analyze_video")
def analyze_video(video_id: str) -> dict:
    """Re-run the analysis pipeline for a video and update its case."""
    db = SessionLocal()
    try:
        video = db.get(Video, video_id)
        if video is None:
            return {"status": "not_found", "video_id": video_id}

        result = analyze(
            {
                "id": video.id,
                "title": video.title,
                "transcript": video.transcript,
                "duration_seconds": video.duration_seconds,
                "views": video.views,
                "author": video.account.username if video.account else "unknown",
            }
        )

        case = db.query(Case).filter(Case.video_id == video_id).one_or_none()
        if case is None:
            return {"status": "no_case", "video_id": video_id}

        case.risk_score = result.risk_score
        case.confidence = result.confidence
        case.category = result.category
        case.severity = result.severity
        case.priority = result.priority
        case.summary = result.summary
        case.verdict = result.verdict
        case.risk_speech = result.breakdown["speech"]
        case.risk_audio = result.breakdown.get("audio", 0.0)
        case.risk_ocr = result.breakdown["ocr"]
        case.risk_visual = result.breakdown["visual"]
        case.risk_metadata = result.breakdown["metadata"]
        case.risk_network = result.breakdown["network"]
        case.timeline = result.timeline
        case.ocr_evidence = result.ocr_evidence
        case.detected_objects = result.detected_objects
        case.risk_factors = result.risk_factors
        case.recommendations = result.recommendations
        db.commit()
        logger.info("Re-analyzed video %s → risk %.1f", video_id, result.risk_score)
        return {"status": "ok", "video_id": video_id, "risk_score": result.risk_score}
    finally:
        db.close()


@celery.task(name="app.tasks.collect_videos")
def collect_videos(n: int = 2, source_id: str | None = None) -> dict:
    """Autonomous collection run — discovers & analyzes new videos."""
    from app.ingestion import collect

    return collect(n=n, source_id=source_id, actor="auto-collector")


@celery.task(name="app.tasks.collect_account")
def collect_account(account_id: str, max_results: int = 10) -> dict:
    """Сбор контента конкретного аккаунта в фоне (тяжёлый путь: скачивание +
    OpenAI-оценка по каждому видео) — снимает блокировку HTTP-запроса."""
    db = SessionLocal()
    try:
        from app.models import Account

        acc = db.get(Account, account_id)
        if acc is None:
            return {"status": "not_found", "account_id": account_id}
        handle = (acc.username or "").lstrip("@")
        plat = (acc.platform or "").lower()
    finally:
        db.close()

    from app.routers.collectors import _dispatch_account

    out = _dispatch_account(plat, handle, max_results)
    logger.info("collect_account %s (%s) → %s", account_id, plat, out.get("status"))
    return out


@celery.task(name="app.tasks.collect_telegram_channels")
def collect_telegram_channels(channels: list[str] | None = None, limit: int = 15) -> dict:
    """Scheduled KZ Telegram monitoring.

    Pulls each target channel through Telethon and creates a Case per substantive
    message via the shared pipeline (``collectors.telegram.run`` → ``create_video_case``).
    Gated on AppSetting ``telegram_autocollect`` (DEFAULT false) so the scheduled beat
    spends no OpenAI tokens until an operator explicitly enables it — mirrors the
    youtube_autocollect gate. The operator-triggered POST /collect/telegram/run and
    /collect/social paths call the collector directly and are unaffected by this flag.
    """
    from app.database import SessionLocal
    from app.settings_store import get_bool

    db = SessionLocal()
    try:
        if not get_bool(db, "telegram_autocollect", False):
            return {"status": "disabled",
                    "reason": "telegram_autocollect=false (enable via AppSetting)"}
    finally:
        db.close()

    from app.collectors import telegram as tg

    if tg.mode() != "real":
        return {"status": "disabled", "reason": tg._missing_reason() or "telegram not configured"}

    targets = channels or tg.target_channels()
    results: list[dict] = []
    total_cases = 0
    for ch in targets:
        try:
            res = tg.run(ch, limit=limit)
        except Exception as exc:  # noqa: BLE001 — one bad channel must not abort the run
            logger.exception("telegram collect failed for %s", ch)
            results.append({"channel": ch, "status": "error", "reason": str(exc)})
            continue
        total_cases += int(res.get("cases_created", 0) or 0)
        results.append(
            {
                "channel": ch,
                "status": res.get("status"),
                "messages": res.get("message_count", 0),
                "cases_created": res.get("cases_created", 0),
                "high_risk": res.get("high_risk_cases", 0),
            }
        )
    logger.info("collect_telegram_channels: %d channels → %d new cases", len(targets), total_cases)
    return {"status": "ok", "channels": len(targets), "cases_created": total_cases, "results": results}


@celery.task(name="app.tasks.collect_social_accounts")
def collect_social_accounts(max_accounts: int = 3, max_videos: int = 8) -> dict:
    """OPTIONAL slow IG/TikTok sweep of watchlist influencers (anti-ban caps).
    Disabled unless ig_tiktok_autocollect=true; operator endpoint is the default."""
    from app.database import SessionLocal
    from app.models import Account

    db = SessionLocal()
    try:
        accts = (
            db.query(Account)
            .filter(
                Account.status == "watchlist",
                Account.platform.in_(["instagram", "Instagram", "tiktok", "TikTok"]),
            )
            .limit(max(1, min(int(max_accounts), 3)))
            .all()
        )
        targets = [((a.platform or "").lower(), a.username) for a in accts]
    finally:
        db.close()

    results: list[dict] = []
    for plat, uname in targets:
        try:
            if "insta" in plat:
                from app.collectors import instagram as ig

                r = ig.run(uname, max_videos)
            else:
                from app.collectors import tiktok as tt

                r = tt.run_authed(uname, max_videos)
            results.append({"platform": plat, "username": uname,
                            "status": r.get("status"), "collected": r.get("collected", 0)})
        except Exception as exc:  # noqa: BLE001
            results.append({"platform": plat, "username": uname,
                            "status": "error", "reason": str(exc)[:120]})
    logger.info("collect_social_accounts: %d accounts", len(targets))
    return {"status": "ok", "accounts": len(targets), "results": results}


@celery.task(name="app.tasks.collect_youtube_channels")
def collect_youtube_channels(max_analyze: int = 20) -> dict:
    """WS5 — scheduled YouTube auto-monitor (search KZ gambling/fraud → WS2 multimodal
    per new short video). Gated on AppSetting youtube_autocollect (DEFAULT false);
    the operator enables it. Cost-guarded inside collect_monitor (daily cap, skips)."""
    from app.database import SessionLocal
    from app.settings_store import get_bool

    db = SessionLocal()
    try:
        if not get_bool(db, "youtube_autocollect", False):
            return {"status": "disabled", "reason": "youtube_autocollect=false (enable via AppSetting)"}
    finally:
        db.close()
    from app.collectors import youtube as yt

    return yt.collect_monitor(max_analyze=max_analyze)


@celery.task(name="app.tasks.ping")
def ping() -> str:
    return "pong"

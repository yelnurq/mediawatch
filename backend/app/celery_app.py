"""Celery application — background AI analysis pipeline.

The compose file launches the worker with ``celery -A app.celery_app.celery``.
"""
from celery import Celery

from app.config import settings

celery = Celery(
    "ai_media_watch",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    result_expires=3600,
)

# Continuous-collection schedule (Celery beat, embedded via `worker -B`).
_beat: dict = {}
if settings.autocollect_enabled:
    _beat["auto-collect"] = {
        "task": "app.tasks.collect_videos",
        "schedule": float(settings.autocollect_interval_seconds),
        "kwargs": {"n": 2},
    }
    # Real KZ Telegram monitoring — pulls the target fraud channels and creates
    # cases through the shared pipeline. Channels post infrequently, so a 30-min
    # cadence avoids Telegram flood limits. No-op until Telethon is authenticated
    # (TELEGRAM_SESSION set), so it is safe to register before login.
    _beat["collect-telegram"] = {
        "task": "app.tasks.collect_telegram_channels",
        "schedule": 1800.0,
    }
    # WS5 — YouTube auto-monitor every 6h. The task self-gates on AppSetting
    # youtube_autocollect (default false), so this is a no-op until an operator enables it.
    _beat["collect-youtube"] = {
        "task": "app.tasks.collect_youtube_channels",
        "schedule": 21600.0,
    }
if settings.digest_enabled:
    _beat["daily-digest"] = {
        "task": "app.tasks_digest.generate_digest",
        "schedule": float(settings.digest_interval_seconds),
    }
    _beat["scan-and-notify"] = {
        "task": "app.tasks_digest.scan_and_notify",
        "schedule": 300.0,
    }
# WS3 — optional slow IG/TikTok sweep; OFF by default (anti-ban). Operator endpoint
# POST /collect/social is the primary path.
if getattr(settings, "ig_tiktok_autocollect", False):
    _beat["collect-social"] = {
        "task": "app.tasks.collect_social_accounts",
        "schedule": 21600.0,  # 6h — slow
    }
if _beat:
    celery.conf.beat_schedule = _beat

# Ensure task modules are imported so the worker registers them.
celery.autodiscover_tasks(["app"])

import app.tasks  # noqa: E402,F401  (register tasks)

try:
    import app.tasks_digest  # noqa: E402,F401  (register digest/notify tasks)
except Exception:  # noqa: BLE001
    pass

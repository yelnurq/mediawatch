"""Collector control router.

Exposes manual run endpoints for each social-media collector plus status &
raw-payload inspection. Collector modules other than YouTube are imported
defensively so a missing module degrades to ``{"status": "disabled"}`` instead
of breaking the whole router import.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.auth import require_role

logger = logging.getLogger("amw.routers.collectors")

router = APIRouter(tags=["collectors"])


# ---------------------------------------------------------------------------
# Defensive collector resolution
# ---------------------------------------------------------------------------
def _resolve(platform: str):
    """Return (run_callable, mode_callable) for a platform, or (None, reason)."""
    try:
        if platform == "youtube":
            from app.collectors import youtube as mod
        elif platform == "telegram":
            from app.collectors import telegram as mod
        elif platform == "instagram":
            from app.collectors import instagram as mod
        elif platform == "tiktok":
            from app.collectors import tiktok as mod
        else:
            return None, f"unknown platform {platform}"
    except ImportError as exc:
        return None, f"{platform} collector not available: {exc}"
    except Exception as exc:  # noqa: BLE001
        return None, f"{platform} collector import error: {exc}"
    run = getattr(mod, "run", None)
    if not callable(run):
        return None, f"{platform} collector has no run()"
    return run, None


def _invoke(platform: str, **kwargs) -> dict:
    run, reason = _resolve(platform)
    if run is None:
        return {"status": "disabled", "platform": platform, "reason": reason}
    try:
        result = run(**kwargs)
        if isinstance(result, dict):
            result.setdefault("platform", platform)
            return result
        return {"status": "ok", "platform": platform, "result": result}
    except TypeError as exc:
        # Signature mismatch with a stub collector → degrade gracefully.
        logger.warning("%s collector signature mismatch: %s", platform, exc)
        return {"status": "disabled", "platform": platform, "reason": str(exc)}
    except Exception as exc:  # noqa: BLE001 — never 500
        logger.exception("%s collector run failed", platform)
        return {"status": "error", "platform": platform, "reason": str(exc)}


# ---------------------------------------------------------------------------
# Run endpoints
# ---------------------------------------------------------------------------
@router.post("/collectors/youtube/run")
def run_youtube(
    query: str = Query("", description="YouTube search query"),
    channel: str = Query("", description="Channel id, @handle or name"),
    max_results: int = Query(10, ge=1, le=50),
    user: dict = Depends(require_role("analyst")),
):
    return _invoke("youtube", query=query, channel=channel, max_results=max_results)


@router.post("/collectors/telegram/run")
def run_telegram(payload: dict = Body(default_factory=dict),
                 user: dict = Depends(require_role("analyst"))):
    return _invoke(
        "telegram",
        channel=payload.get("channel", ""),
        limit=int(payload.get("limit", 20) or 20),
    )


@router.post("/collectors/instagram/run")
def run_instagram(payload: dict = Body(default_factory=dict),
                  user: dict = Depends(require_role("analyst"))):
    return _invoke(
        "instagram",
        target=payload.get("target") or payload.get("handle") or payload.get("username", ""),
        max_results=int(payload.get("max_results", 12) or 12),
    )


@router.post("/collectors/tiktok/run")
def run_tiktok(payload: dict = Body(default_factory=dict),
               user: dict = Depends(require_role("analyst"))):
    return _invoke(
        "tiktok",
        query_or_user=payload.get("query_or_user") or payload.get("query")
        or payload.get("username", ""),
        max_results=int(payload.get("max_results", 12) or 12),
    )


@router.post("/collect/social")
def collect_social(payload: dict = Body(default_factory=dict),
                   user: dict = Depends(require_role("analyst"))):
    """WS3 — operator-triggered AUTHENTICATED IG/TikTok multimodal collection for ONE
    account. Lists recent videos → WS2 pipeline (real ASR/Vision/OCR) → Case +
    comments + cross-platform discovery frontier. Anti-ban: per-run cap ≤8 videos,
    randomized 3–8s delays, no auto-loop. Secrets read from ENV only."""
    platform = (payload.get("platform") or "").strip().lower()
    username = (payload.get("username") or "").strip()
    max_results = max(1, min(int(payload.get("max_results", 8) or 8), 8))
    if not username:
        return {"status": "error", "reason": "username required"}
    if platform in ("instagram", "ig"):
        from app.collectors import instagram as ig
        # instagrapi dropped → IG via existing Graph-API/Playwright fallback.
        return ig.run(username, max_results)
    if platform in ("tiktok", "tt"):
        from app.collectors import tiktok as tt
        return tt.run_authed(username, max_results)
    return {"status": "error", "reason": f"unsupported platform '{platform}' (instagram|tiktok)"}


@router.post("/collect/youtube")
def collect_youtube(payload: dict = Body(default_factory=dict),
                    user: dict = Depends(require_role("analyst"))):
    """WS5 — manual trigger of the YouTube auto-monitor: search KZ gambling/fraud
    queries → run each NEW short video through the WS2 multimodal pipeline. Cost-
    guarded (daily cap 20, skips >180s + duplicates + licensed channels)."""
    from app.collectors import youtube as yt

    return yt.collect_monitor(
        queries=payload.get("queries") or None,
        per_query=max(1, min(int(payload.get("per_query", 5) or 5), 10)),
        max_analyze=max(1, min(int(payload.get("max_analyze", 20) or 20), 20)),
    )


@router.post("/collectors/account/{account_id}/collect")
def collect_account(account_id: str, max_results: int = Query(10, ge=1, le=50),
                    db: Session = Depends(get_db),
                    user: dict = Depends(require_role("analyst"))):
    """Спарсить контент конкретного аккаунта через коллектор его платформы.

    Работает, только если для платформы заданы ключи доступа (иначе возвращает
    status=disabled с причиной). Это требование самих площадок.
    """
    from app.models import Account

    acc = db.get(Account, account_id)
    if acc is None:
        return {"status": "not_found", "reason": "Аккаунт не найден"}
    handle = (acc.username or "").lstrip("@")
    plat = (acc.platform or "").lower()

    # Сбор тяжёлый (скачивание + OpenAI-оценка по каждому видео) — выносим в
    # фоновый воркер, чтобы HTTP-запрос не висел десятки секунд и не упирался в
    # таймаут шлюза (источник прежних 500). Если брокер недоступен — синхронно.
    try:
        from app.tasks import collect_account as _task

        t = _task.delay(account_id, max_results)
        return {"status": "queued", "task_id": t.id, "account_id": account_id,
                "platform": acc.platform}
    except Exception as exc:  # noqa: BLE001 — broker down → graceful inline run
        logger.warning("collect enqueue failed, running inline: %s", exc)
        return _dispatch_account(plat, handle, max_results)


def _dispatch_account(plat: str, handle: str, max_results: int) -> dict:
    """Маршрутизация сбора по платформе (общая для эндпоинта и Celery-задачи)."""
    if plat == "youtube":
        return _invoke("youtube", query="", channel=handle, max_results=max_results)
    if plat == "telegram":
        return _invoke("telegram", channel=handle, limit=max_results)
    if plat == "instagram":
        return _invoke("instagram", target=handle, max_results=max_results)
    if plat in ("tiktok", "x", "facebook"):
        return _invoke("tiktok" if plat == "tiktok" else plat, query_or_user=handle,
                       max_results=max_results)
    return {"status": "disabled", "platform": plat,
            "reason": f"Для платформы «{plat}» коллектор не настроен"}


@router.post("/collectors/account/{account_id}/enrich")
def enrich_account(account_id: str, db: Session = Depends(get_db),
                   user: dict = Depends(require_role("analyst"))):
    """§1 — авто-сбор профиля аккаунта: описание, подписчики, число публикаций,
    внешние ссылки, контакты, дата анализа. Для YouTube — реально (ключ есть);
    для остальных площадок — gated (нужны их ключи/куки)."""
    from datetime import datetime

    from app.models import Account, ActivityEvent

    acc = db.get(Account, account_id)
    if acc is None:
        return {"status": "not_found", "reason": "Аккаунт не найден"}
    handle = (acc.username or "").lstrip("@")
    plat = (acc.platform or "").lower()

    if plat != "youtube":
        return {"status": "disabled", "platform": plat,
                "reason": f"Авто-сбор профиля для «{acc.platform}» требует ключей/куки площадки"}

    try:
        from app.collectors import youtube as yt

        prof = yt.fetch_profile(handle)
    except Exception as exc:  # noqa: BLE001
        logger.warning("enrich import/fetch failed: %s", exc)
        return {"status": "error", "reason": str(exc)[:160]}

    if prof.get("mode") != "real":
        return {"status": prof.get("mode", "fallback"), "reason": prof.get("reason", "профиль недоступен")}

    acc.display_name = prof.get("display_name") or acc.display_name
    acc.bio = prof.get("bio") or acc.bio
    acc.followers = int(prof.get("followers") or acc.followers or 0)
    acc.media_count = int(prof.get("media_count") or 0)
    acc.external_links = prof.get("external_links") or []
    acc.contacts = prof.get("contacts") or []
    acc.country = prof.get("country") or acc.country
    acc.last_analyzed_at = datetime.utcnow()
    db.add(ActivityEvent(kind="system", actor="enrich", case_id=None,
                         message=f"Профиль @{acc.username} обновлён: {acc.followers} подписчиков, "
                                 f"{acc.media_count} публикаций, ссылок {len(acc.external_links)}"))
    db.commit()
    return {
        "status": "ok", "platform": "youtube", "account_id": acc.id,
        "display_name": acc.display_name, "followers": acc.followers,
        "media_count": acc.media_count, "external_links": acc.external_links,
        "contacts": acc.contacts, "country": acc.country,
        "bio_chars": len(acc.bio or ""), "last_analyzed_at": acc.last_analyzed_at.isoformat(),
    }


# ---------------------------------------------------------------------------
# Status & raw inspection
# ---------------------------------------------------------------------------
@router.get("/collectors/status")
def status(db: Session = Depends(get_db)):
    out = {}
    for platform in ("youtube", "telegram", "instagram", "tiktok"):
        run, reason = _resolve(platform)
        if run is None:
            out[platform] = {"available": False, "mode": "disabled", "reason": reason}
            continue
        mode_fn = None
        try:
            if platform == "youtube":
                from app.collectors import youtube as mod
            elif platform == "telegram":
                from app.collectors import telegram as mod
            elif platform == "instagram":
                from app.collectors import instagram as mod
            else:
                from app.collectors import tiktok as mod
            mode_fn = getattr(mod, "mode", None)
        except Exception:  # noqa: BLE001
            mode_fn = None
        try:
            mode = mode_fn() if callable(mode_fn) else "unknown"
        except Exception as exc:  # noqa: BLE001
            mode = "disabled"
            reason = str(exc)
        out[platform] = {"available": True, "mode": mode, "reason": reason or ""}

    counts = {"raw_payloads": 0, "collected_videos": 0}
    try:
        from app.models_collect import CollectedVideo, RawPayload

        counts["raw_payloads"] = db.query(RawPayload).count()
        counts["collected_videos"] = db.query(CollectedVideo).count()
    except Exception as exc:  # noqa: BLE001
        logger.debug("collector counts unavailable: %s", exc)

    return {"status": "ok", "collectors": out, "counts": counts}


@router.get("/collectors/raw/{id}")
def get_raw(id: int, db: Session = Depends(get_db)):
    try:
        from app.models_collect import RawPayload
    except Exception as exc:  # noqa: BLE001
        return {"status": "disabled", "reason": str(exc)}
    row = db.get(RawPayload, id)
    if not row:
        return {"status": "not_found", "id": id}
    return {
        "status": "ok",
        "id": row.id,
        "platform": row.platform,
        "kind": row.kind,
        "external_id": row.external_id,
        "fetched_at": row.fetched_at.isoformat() if row.fetched_at else None,
        "payload": row.payload,
    }

"""YouTube collector.

Pulls fresh videos from the **YouTube Data API v3** (``google-api-python-client``)
and fetches transcripts via ``youtube-transcript-api``. Persists raw JSON +
normalized rows, ensures a ``Source`` exists, logs an ``ActivityEvent`` and
creates a Case per collected video through the shared pipeline helper.

The collector is *real* only when ``YOUTUBE_API_KEY`` is set **and** the
``googleapiclient`` package is installed; otherwise it records ``disabled`` and
returns a graceful summary. Heavy/optional deps are imported lazily so the base
image always boots.
"""
from __future__ import annotations

import logging
from datetime import datetime

from app.capabilities import env, has_module, record
from app.collectors import create_video_case, persist_raw
from app.database import SessionLocal
from app.models import ActivityEvent, Source

logger = logging.getLogger("amw.collectors.youtube")

PROVIDER = "collector.youtube"
SOURCE_ID = "src_youtube_api"


def mode() -> str:
    """Return ``real`` when the API key and the google client are available."""
    if has_module("googleapiclient") and env("YOUTUBE_API_KEY"):
        return "real"
    return "disabled"


def _ensure_source(db) -> Source:
    src = db.get(Source, SOURCE_ID)
    if not src:
        src = Source(
            id=SOURCE_ID,
            platform="youtube",
            name="YouTube Data API v3",
            handle="",
            status="active",
        )
        db.add(src)
        db.flush()
    return src


def _parse_int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _fetch_transcript(video_id: str) -> str:
    """Best-effort transcript fetch. Returns '' on any failure or missing dep."""
    if not has_module("youtube_transcript_api"):
        return ""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # lazy
    except ImportError:
        return ""
    try:
        chunks = YouTubeTranscriptApi.get_transcript(video_id)
        return " ".join(c.get("text", "") for c in chunks).strip()
    except Exception as exc:  # noqa: BLE001 — transcripts are frequently disabled
        logger.debug("transcript unavailable for %s: %s", video_id, exc)
        return ""


def run(query: str = "", channel: str = "", max_results: int = 10) -> dict:
    """Collect YouTube videos matching ``query`` and/or ``channel``.

    Returns a summary dict. Never raises; on missing dependency or key returns
    ``{"status": "disabled", ...}``.
    """
    if not has_module("googleapiclient"):
        record(PROVIDER, "disabled", "google-api-python-client not installed")
        return {"status": "disabled", "reason": "google-api-python-client not installed"}

    api_key = env("YOUTUBE_API_KEY")
    if not api_key:
        record(PROVIDER, "disabled", "YOUTUBE_API_KEY not set")
        return {"status": "disabled", "reason": "YOUTUBE_API_KEY not set"}

    try:
        from googleapiclient.discovery import build  # lazy
    except ImportError:
        record(PROVIDER, "disabled", "googleapiclient import failed")
        return {"status": "disabled", "reason": "googleapiclient import failed"}

    max_results = max(1, min(int(max_results or 10), 50))
    record(PROVIDER, "real", "youtube data api v3")

    db = SessionLocal()
    try:
        youtube = build("youtube", "v3", developerKey=api_key, cache_discovery=False)

        # 1. Resolve channel handle/id → uploads if a channel is given.
        channel_id = ""
        if channel:
            channel_id = _resolve_channel(youtube, channel)

        # 2. Search for video ids.
        search_kwargs = {
            "part": "id,snippet",
            "type": "video",
            "maxResults": max_results,
            "order": "date",
        }
        if query:
            search_kwargs["q"] = query
        if channel_id:
            search_kwargs["channelId"] = channel_id
        if not query and not channel_id:
            record(PROVIDER, "real", "no query/channel given")
            return {"status": "ok", "collected": 0, "reason": "no query or channel provided"}

        try:
            search_resp = youtube.search().list(**search_kwargs).execute()
        except Exception as exc:  # noqa: BLE001 — API/network/quota errors
            logger.warning("youtube search failed: %s", exc)
            record(PROVIDER, "fallback", f"search error: {exc}")
            return {"status": "error", "reason": str(exc), "collected": 0}

        persist_raw(db, "youtube", "search", query or channel or "", search_resp)

        video_ids = [
            item["id"]["videoId"]
            for item in search_resp.get("items", [])
            if item.get("id", {}).get("videoId")
        ]
        if not video_ids:
            db.commit()
            return {"status": "ok", "collected": 0, "video_ids": []}

        # 3. Fetch full details (snippet + statistics + contentDetails).
        try:
            details_resp = (
                youtube.videos()
                .list(part="snippet,statistics,contentDetails", id=",".join(video_ids))
                .execute()
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("youtube videos.list failed: %s", exc)
            record(PROVIDER, "fallback", f"videos.list error: {exc}")
            return {"status": "error", "reason": str(exc), "collected": 0}

        source = _ensure_source(db)
        created: list[dict] = []
        now = datetime.utcnow()

        for item in details_resp.get("items", []):
            vid = item.get("id", "")
            snippet = item.get("snippet", {})
            stats = item.get("statistics", {})
            content = item.get("contentDetails", {})

            raw = persist_raw(db, "youtube", "video", vid, item)
            transcript = _fetch_transcript(vid)

            normalized = {
                "platform": "youtube",
                "external_id": vid,
                "account_handle": snippet.get("channelTitle", ""),
                "caption": snippet.get("title", ""),
                "url": f"https://www.youtube.com/watch?v={vid}",
                "transcript": transcript or snippet.get("description", ""),
                "metrics": {
                    "views": _parse_int(stats.get("viewCount")),
                    "likes": _parse_int(stats.get("likeCount")),
                    "shares": 0,
                    "comments": _parse_int(stats.get("commentCount")),
                    "duration_seconds": _iso8601_duration_seconds(
                        content.get("duration", "")
                    ),
                },
                "source_id": source.id,
                "raw_payload_id": raw.id,
                "actor": "youtube-collector",
            }
            outcome = create_video_case(db, normalized)
            created.append({"external_id": vid, **outcome})

            source.collected += 1
            if outcome["risk_score"] >= 70:
                source.flagged += 1

        source.last_run = now
        db.add(
            ActivityEvent(
                kind="ingest",
                actor="youtube-collector",
                message=f"YouTube collector fetched {len(created)} videos "
                f"(query={query!r} channel={channel!r})",
                meta={"collected": len(created), "query": query, "channel": channel},
                created_at=now,
            )
        )
        db.commit()
        return {
            "status": "ok",
            "mode": "real",
            "collected": len(created),
            "items": created,
        }
    except Exception as exc:  # noqa: BLE001 — never crash the app/endpoint
        db.rollback()
        logger.exception("youtube collector crashed")
        record(PROVIDER, "fallback", f"unexpected error: {exc}")
        return {"status": "error", "reason": str(exc), "collected": 0}
    finally:
        db.close()


KZ_SEARCH_QUERIES = [
    "казино казахстан 2025",
    "1xbet казахстан бонус промокод",
    "mostbet pin-up 1win казахстан",
    "финансовая пирамида казахстан вложения",
    "букмекер ставки казахстан выигрыш",
    "быстрый заработок казахстан схема",
    "казино онлайн бонус казахстан",
    "betano melbet slotica казахстан",
]

_YT_DAILY_CAP = 20
_YT_MAX_DURATION = 180  # seconds — skip longer (Whisper/Vision cost guard)


def collect_monitor(
    queries: list[str] | None = None, per_query: int = 5, max_analyze: int = 20,
    max_duration: int = _YT_MAX_DURATION,
) -> dict:
    """WS5 — auto-monitor: search KZ gambling/fraud YouTube and run each NEW short
    video through the WS2 multimodal pipeline (``routers.media._process_media``).

    Cost-guarded: dedups on the videos table, skips >max_duration and licensed
    channels BEFORE downloading, honours a daily cap. Reuses the WS2 analysis
    verbatim — no re-implementation. Never raises; secrets from ENV only."""
    summary = {
        "status": "ok", "queries_run": 0, "videos_found": 0, "skipped_dup": 0,
        "skipped_long": 0, "skipped_licensed": 0, "analyzed": 0, "cases_created": 0,
        "high_risk_cases": 0, "cost_estimate_usd": 0.0, "items": [],
    }
    if not (has_module("googleapiclient") and env("YOUTUBE_API_KEY")):
        return {**summary, "status": "disabled", "reason": "YOUTUBE_API_KEY / google client missing"}
    try:
        from googleapiclient.discovery import build  # lazy
    except ImportError:
        return {**summary, "status": "disabled", "reason": "googleapiclient import failed"}

    from app.collectors import check_licensed
    from app.models import Video
    from app.providers import media_fetch
    from app.routers.media import _process_media

    queries = queries or KZ_SEARCH_QUERIES
    max_analyze = max(1, int(max_analyze or 20))
    cost = 0.0
    db = SessionLocal()
    try:
        midnight = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        yt_today = (
            db.query(Video)
            .filter(Video.source_id == SOURCE_ID, Video.publish_date >= midnight)
            .count()
        )
        if yt_today >= _YT_DAILY_CAP:
            return {**summary, "status": "capped",
                    "reason": f"daily cap {_YT_DAILY_CAP} reached", "yt_today": yt_today}

        youtube = build("youtube", "v3", developerKey=env("YOUTUBE_API_KEY"), cache_discovery=False)
        source = _ensure_source(db)
        record(PROVIDER, "real", "youtube monitor")

        for q in queries:
            if summary["analyzed"] >= max_analyze or yt_today + summary["cases_created"] >= _YT_DAILY_CAP:
                break
            summary["queries_run"] += 1
            try:
                sresp = youtube.search().list(
                    part="id,snippet", q=q, type="video", regionCode="KZ",
                    relevanceLanguage="ru", order="date",
                    maxResults=max(1, min(int(per_query or 5), 10)), videoDuration="short",
                ).execute()
            except Exception as exc:  # noqa: BLE001 — quota/network per query
                logger.warning("yt monitor search failed (%s): %s", q, exc)
                continue
            items = sresp.get("items", [])
            summary["videos_found"] += len(items)
            vids = [it["id"]["videoId"] for it in items if it.get("id", {}).get("videoId")]
            if not vids:
                continue
            try:
                dresp = youtube.videos().list(part="contentDetails,snippet", id=",".join(vids)).execute()
            except Exception as exc:  # noqa: BLE001
                logger.warning("yt monitor videos.list failed: %s", exc)
                continue
            for d in dresp.get("items", []):
                if summary["analyzed"] >= max_analyze or yt_today + summary["cases_created"] >= _YT_DAILY_CAP:
                    break
                vid = d.get("id", "")
                url = f"https://www.youtube.com/watch?v={vid}"
                sn = d.get("snippet", {})
                ctitle = sn.get("channelTitle", "")
                dur = _iso8601_duration_seconds(d.get("contentDetails", {}).get("duration", ""))
                # --- cost-saving filters BEFORE download ---
                if db.query(Video).filter(Video.url == url).first() is not None:
                    summary["skipped_dup"] += 1
                    continue
                if dur and dur > max_duration:
                    summary["skipped_long"] += 1
                    continue
                if check_licensed(db, ctitle):  # licensed channel → no violation, skip
                    summary["skipped_licensed"] += 1
                    continue
                # --- download (direct for YouTube) + WS2 multimodal pipeline ---
                data = media_fetch.download(url, max_seconds=max_duration, max_mb=50)
                if not data:
                    continue
                res = _process_media(
                    db, data=data, filename="video.mp4", content_type="video/mp4",
                    platform="YouTube", username=ctitle, title=sn.get("title", ""),
                    media_url=url, source=source, actor="youtube-collect",
                )
                summary["analyzed"] += 1
                cost += 0.006 * (max(dur, 1) / 60.0) + 0.01  # Whisper/min + Vision (~4 frames)
                if res.get("status") != "error" and res.get("case_id"):
                    summary["cases_created"] += 1
                    risk = res.get("risk_score") or 0
                    if risk >= 70:
                        summary["high_risk_cases"] += 1
                    summary["items"].append({
                        "url": url, "case_id": res.get("case_id"), "risk": risk,
                        "category": res.get("category"), "channel": ctitle,
                    })
        summary["cost_estimate_usd"] = round(cost, 3)
        return summary
    except Exception as exc:  # noqa: BLE001
        logger.exception("youtube monitor crashed")
        return {**summary, "status": "error", "reason": str(exc)[:160]}
    finally:
        db.close()


# --- WS-B spec-compatible aliases -------------------------------------------------------
# The KZ YouTube fraud auto-monitor is collect_monitor(); these names expose it under the
# identifiers the WS-B spec/verification expects, without duplicating any logic.
KZ_FRAUD_QUERIES = KZ_SEARCH_QUERIES


def collect_youtube_fraud(
    db=None, limit_per_query: int = 5, max_analyze: int = _YT_DAILY_CAP,
    queries: list[str] | None = None,
) -> dict:
    """Spec-named entry point for the KZ YouTube fraud auto-monitor.

    Thin adapter over collect_monitor() — which manages its own DB session, so the optional
    ``db`` argument is accepted for call-site compatibility and intentionally unused. Reuses
    the WS2 multimodal pipeline (_process_media) verbatim; creates nothing new.
    """
    return collect_monitor(
        queries=queries or KZ_FRAUD_QUERIES,
        per_query=limit_per_query,
        max_analyze=max_analyze,
    )


def fetch_profile(channel: str) -> dict:
    """§1 — реальный профиль YouTube-канала (snippet + statistics).

    Возвращает {mode, display_name, bio, followers, media_count, views_total,
    external_links, contacts, country, handle, channel_id}. Никогда не бросает;
    gated на ключ+модуль.
    """
    import re

    if not has_module("googleapiclient"):
        return {"mode": "disabled", "reason": "google-api-python-client not installed"}
    api_key = env("YOUTUBE_API_KEY")
    if not api_key:
        return {"mode": "disabled", "reason": "YOUTUBE_API_KEY not set"}
    try:
        from googleapiclient.discovery import build

        youtube = build("youtube", "v3", developerKey=api_key, cache_discovery=False)
        cid = _resolve_channel(youtube, channel)
        if not cid:
            return {"mode": "fallback", "reason": "канал не найден"}
        resp = youtube.channels().list(part="snippet,statistics", id=cid).execute()
        items = resp.get("items", [])
        if not items:
            return {"mode": "fallback", "reason": "канал не найден"}
        sn = items[0].get("snippet", {})
        st = items[0].get("statistics", {})
        desc = sn.get("description", "") or ""

        links = sorted(set(re.findall(r"https?://[^\s)\]]+", desc)))[:12]
        contacts: list[dict] = []
        for tg in re.findall(r"(?:t\.me/|telegram\.me/|@)([A-Za-z0-9_]{4,32})", desc):
            contacts.append({"type": "telegram", "value": "@" + tg})
        for em in re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", desc):
            contacts.append({"type": "email", "value": em})
        # дедуп контактов
        seen = set()
        contacts = [c for c in contacts if not (c["value"] in seen or seen.add(c["value"]))][:12]

        return {
            "mode": "real",
            "channel_id": cid,
            "display_name": sn.get("title", "") or "",
            "bio": desc,
            "followers": int(st.get("subscriberCount", 0) or 0),
            "media_count": int(st.get("videoCount", 0) or 0),
            "views_total": int(st.get("viewCount", 0) or 0),
            "external_links": links,
            "contacts": contacts,
            "country": sn.get("country", "") or "",
            "handle": sn.get("customUrl", "") or "",
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("fetch_profile failed for %s: %s", channel, exc)
        return {"mode": "fallback", "reason": str(exc)[:160]}


def fetch_comments(video_external_id: str, max_results: int = 50) -> dict:
    """§2/§8 — реальные комментарии к ролику (commentThreads). Возвращает
    {mode, comments:[{author, text, likes}]}. Комментарии могут быть отключены
    (403) — тогда mode='fallback'. Никогда не бросает."""
    if not has_module("googleapiclient"):
        return {"mode": "disabled", "comments": [], "reason": "google-api-python-client not installed"}
    api_key = env("YOUTUBE_API_KEY")
    if not api_key:
        return {"mode": "disabled", "comments": [], "reason": "YOUTUBE_API_KEY not set"}
    if not video_external_id:
        return {"mode": "fallback", "comments": [], "reason": "нет внешнего id видео"}
    try:
        from googleapiclient.discovery import build

        youtube = build("youtube", "v3", developerKey=api_key, cache_discovery=False)
        resp = (
            youtube.commentThreads()
            .list(part="snippet", videoId=video_external_id,
                  maxResults=max(1, min(int(max_results or 50), 100)),
                  order="relevance", textFormat="plainText")
            .execute()
        )
        comments = []
        for it in resp.get("items", []):
            top = it.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
            comments.append({
                "author": top.get("authorDisplayName", "") or "",
                "text": (top.get("textDisplay", "") or "").strip(),
                "likes": int(top.get("likeCount", 0) or 0),
            })
        return {"mode": "real", "comments": comments}
    except Exception as exc:  # noqa: BLE001
        logger.info("fetch_comments failed for %s: %s", video_external_id, str(exc)[:120])
        return {"mode": "fallback", "comments": [], "reason": str(exc)[:160]}


def _resolve_channel(youtube, channel: str) -> str:
    """Resolve a channel id / handle / name to a channel id. Returns '' on failure."""
    channel = channel.strip()
    if channel.startswith("UC") and len(channel) == 24:
        return channel
    try:
        if channel.startswith("@"):
            resp = (
                youtube.channels()
                .list(part="id", forHandle=channel)
                .execute()
            )
            items = resp.get("items", [])
            if items:
                return items[0]["id"]
        # Fall back to a channel search.
        resp = (
            youtube.search()
            .list(part="id", type="channel", q=channel.lstrip("@"), maxResults=1)
            .execute()
        )
        items = resp.get("items", [])
        if items:
            return items[0]["id"]["channelId"]
    except Exception as exc:  # noqa: BLE001
        logger.debug("channel resolve failed for %s: %s", channel, exc)
    return ""


def _iso8601_duration_seconds(duration: str) -> int:
    """Parse an ISO-8601 duration (e.g. ``PT1H2M3S``) into seconds."""
    if not duration or not duration.startswith("P"):
        return 0
    import re

    match = re.match(
        r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration
    )
    if not match:
        return 0
    days, hours, minutes, seconds = (int(g) if g else 0 for g in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds

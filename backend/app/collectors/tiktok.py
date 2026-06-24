"""TikTok collector.

Two acquisition strategies, tried in priority order:

1. **TikTok Research API** (official) — ``POST /v2/oauth/token/`` for an OAuth
   *client-credentials* access token, then ``POST /v2/research/video/query/`` to
   query videos by keyword or username. Gated on ``TIKTOK_CLIENT_KEY`` and
   ``TIKTOK_CLIENT_SECRET``. Uses ``httpx`` (already a base dependency).

2. **Playwright scraper** (fallback) — a headless-browser scrape of the public
   web UI, activated only when ``ENABLE_PLAYWRIGHT`` is truthy and the optional
   ``playwright`` package + browser binaries are installed. Imported lazily.

When neither path is available the collector records itself as ``disabled`` via
the capability registry and returns a graceful, non-raising result so the base
image always boots.

Persists the verbatim provider payload (``persist_raw``) and the normalized item
(``create_video_case`` → Video + Case + CollectedVideo) through the shared
collector helpers. Register in ``app/routers/collectors.py``.
"""
from __future__ import annotations

import logging
from datetime import datetime

from app.capabilities import env, env_flag, has_module, record
from app.collectors import create_video_case, persist_raw
from app.database import SessionLocal
from app.models import ActivityEvent, Source

logger = logging.getLogger("amw.collectors.tiktok")

PROVIDER = "collector.tiktok"
SOURCE_ID = "src_tiktok_research"

# TikTok Research API endpoints.
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
QUERY_URL = "https://open.tiktokapis.com/v2/research/video/query/"

# Fields requested from the Research API (comma-joined in the query string).
_VIDEO_FIELDS = (
    "id,video_description,create_time,region_code,share_count,view_count,"
    "like_count,comment_count,username,hashtag_names,music_id,voice_to_text,"
    "duration"
)


# ---------------------------------------------------------------------------
# Capability detection
# ---------------------------------------------------------------------------
def mode() -> str:
    """Return the active acquisition mode.

    * ``real``     — Research API credentials present (httpx is a base dep).
    * ``fallback`` — no API creds but Playwright scraping is enabled+installed.
    * ``disabled`` — nothing available.
    """
    if _research_ready():
        return "real"
    if _playwright_ready():
        return "fallback"
    return "disabled"


def _research_ready() -> bool:
    return bool(
        has_module("httpx")
        and env("TIKTOK_CLIENT_KEY")
        and env("TIKTOK_CLIENT_SECRET")
    )


def _playwright_ready() -> bool:
    return bool(env_flag("ENABLE_PLAYWRIGHT") and has_module("playwright"))


def _missing_reason() -> str:
    if not has_module("httpx"):
        return "httpx not installed and Playwright fallback unavailable"
    if not (env("TIKTOK_CLIENT_KEY") and env("TIKTOK_CLIENT_SECRET")):
        if not env_flag("ENABLE_PLAYWRIGHT"):
            return (
                "TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET not set and "
                "ENABLE_PLAYWRIGHT not enabled"
            )
        if not has_module("playwright"):
            return (
                "TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET not set and "
                "playwright not installed"
            )
    return "tiktok collector unavailable"


# ---------------------------------------------------------------------------
# Source bookkeeping
# ---------------------------------------------------------------------------
def _ensure_source(db) -> Source:
    src = db.get(Source, SOURCE_ID)
    if not src:
        src = Source(
            id=SOURCE_ID,
            platform="tiktok",
            name="TikTok Research API",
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


# ---------------------------------------------------------------------------
# TikTok Research API
# ---------------------------------------------------------------------------
def _get_access_token() -> str:
    """OAuth client-credentials grant. Returns '' on any failure."""
    try:
        import httpx  # lazy (base dep)
    except ImportError:
        return ""
    try:
        resp = httpx.post(
            TOKEN_URL,
            data={
                "client_key": env("TIKTOK_CLIENT_KEY"),
                "client_secret": env("TIKTOK_CLIENT_SECRET"),
                "grant_type": "client_credentials",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=30.0,
        )
        resp.raise_for_status()
        token = resp.json().get("access_token", "")
        return token or ""
    except Exception as exc:  # noqa: BLE001 — auth/network errors must not crash
        logger.warning("tiktok token request failed: %s", exc)
        return ""


def _build_query(query: str, username: str) -> dict:
    """Build the Research API boolean ``query`` object."""
    conditions: list[dict] = []
    if username:
        conditions.append(
            {
                "operation": "EQ",
                "field_name": "username",
                "field_values": [username.lstrip("@")],
            }
        )
    if query:
        conditions.append(
            {
                "operation": "IN",
                "field_name": "keyword",
                "field_values": [query],
            }
        )
    return {"and": conditions}


def _research_collect(db, query: str, username: str, max_results: int) -> dict:
    """Query the Research API and persist results. Returns a summary dict."""
    try:
        import httpx  # lazy (base dep)
    except ImportError:
        record(PROVIDER, "disabled", "httpx import failed")
        return {"status": "disabled", "reason": "httpx import failed", "collected": 0}

    token = _get_access_token()
    if not token:
        # Auth failed — degrade to the scraper if it's available.
        if _playwright_ready():
            logger.info("tiktok research auth failed; falling back to playwright")
            return _playwright_collect(db, query, username, max_results)
        record(PROVIDER, "fallback", "research api auth failed")
        return {"status": "error", "reason": "research api authentication failed", "collected": 0}

    record(PROVIDER, "real", "tiktok research api")

    # The API window requires a date range; use a recent ~30-day window.
    now = datetime.utcnow()
    end_date = now.strftime("%Y%m%d")
    start_date = (now.replace(day=1) if now.day > 1 else now).strftime("%Y%m%d")

    body = {
        "query": _build_query(query, username),
        "start_date": start_date,
        "end_date": end_date,
        "max_count": max(1, min(int(max_results or 10), 100)),
    }

    try:
        resp = httpx.post(
            QUERY_URL,
            params={"fields": _VIDEO_FIELDS},
            json=body,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            timeout=60.0,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:  # noqa: BLE001 — API/network/quota errors
        logger.warning("tiktok research query failed: %s", exc)
        if _playwright_ready():
            return _playwright_collect(db, query, username, max_results)
        record(PROVIDER, "fallback", f"query error: {exc}")
        return {"status": "error", "reason": str(exc), "collected": 0}

    persist_raw(db, "tiktok", "search", query or username or "", data)
    videos = (data.get("data") or {}).get("videos") or []
    return _persist_items(db, videos, query, username, mode_label="real")


# ---------------------------------------------------------------------------
# Playwright fallback scraper
# ---------------------------------------------------------------------------
def _playwright_collect(db, query: str, username: str, max_results: int) -> dict:
    """Scrape public TikTok pages with Playwright. Returns a summary dict."""
    if not _playwright_ready():
        record(PROVIDER, "disabled", _missing_reason())
        return {"status": "disabled", "reason": _missing_reason(), "collected": 0}

    try:
        from playwright.sync_api import sync_playwright  # lazy (optional dep)
    except ImportError:
        record(PROVIDER, "disabled", "playwright import failed")
        return {"status": "disabled", "reason": "playwright import failed", "collected": 0}

    record(PROVIDER, "fallback", "playwright scraper")

    if username:
        url = f"https://www.tiktok.com/@{username.lstrip('@')}"
    elif query:
        from urllib.parse import quote

        url = f"https://www.tiktok.com/search?q={quote(query)}"
    else:
        return {"status": "ok", "collected": 0, "reason": "no query or username provided"}

    from app.collectors import cookies_from_env, playwright_proxy

    items: list[dict] = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, proxy=playwright_proxy())
            try:
                context = browser.new_context(
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0 Safari/537.36"
                    ),
                    locale="en-US",
                )
                cookies = cookies_from_env("TIKTOK_COOKIES", ".tiktok.com")
                if cookies:
                    context.add_cookies(cookies)
                page = context.new_page()
                page.goto(url, wait_until="networkidle", timeout=45_000)
                # TikTok embeds a SIGI_STATE / __UNIVERSAL_DATA JSON blob.
                items = _extract_from_page(page, max_results)
            finally:
                browser.close()
    except Exception as exc:  # noqa: BLE001 — scraping is best-effort
        logger.warning("tiktok playwright scrape failed: %s", exc)
        record(PROVIDER, "fallback", f"scrape error: {exc}")
        return {"status": "error", "reason": str(exc), "collected": 0}

    if items:
        persist_raw(db, "tiktok", "scrape", query or username or "", {"items": items})
    return _persist_items(db, items, query, username, mode_label="fallback")


def _extract_from_page(page, max_results: int) -> list[dict]:
    """Pull video item structs out of TikTok's embedded JSON. Best-effort."""
    import json
    import re

    html = page.content()
    out: list[dict] = []

    # Newer pages: <script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">{...}</script>
    for pattern in (
        r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>',
        r'<script id="SIGI_STATE"[^>]*>(.*?)</script>',
    ):
        m = re.search(pattern, html, re.DOTALL)
        if not m:
            continue
        try:
            blob = json.loads(m.group(1))
        except (ValueError, TypeError):
            continue
        out = _collect_item_modules(blob)
        if out:
            break

    return out[: max(1, min(int(max_results or 10), 100))]


def _collect_item_modules(blob) -> list[dict]:
    """Walk the embedded JSON for ItemModule-style video records."""
    found: list[dict] = []

    def visit(node):
        if isinstance(node, dict):
            # SIGI_STATE.ItemModule maps videoId -> item struct.
            if "ItemModule" in node and isinstance(node["ItemModule"], dict):
                found.extend(node["ItemModule"].values())
            for v in node.values():
                visit(v)
        elif isinstance(node, list):
            for v in node:
                visit(v)

    visit(blob)
    return found


def _normalize_scraped(item: dict) -> dict:
    """Convert a scraped ItemModule struct into the common normalized shape."""
    stats = item.get("stats") or item.get("statsV2") or {}
    author = item.get("author")
    if isinstance(author, dict):
        handle = author.get("uniqueId", "")
    else:
        handle = str(author or "")
    vid = str(item.get("id", ""))
    return {
        "external_id": vid,
        "account_handle": handle,
        "caption": item.get("desc", ""),
        "url": f"https://www.tiktok.com/@{handle}/video/{vid}" if handle and vid else "",
        "transcript": item.get("desc", ""),
        "metrics": {
            "views": _parse_int(stats.get("playCount")),
            "likes": _parse_int(stats.get("diggCount")),
            "shares": _parse_int(stats.get("shareCount")),
            "comments": _parse_int(stats.get("commentCount")),
            "duration_seconds": _parse_int((item.get("video") or {}).get("duration")),
        },
    }


def _normalize_research(item: dict) -> dict:
    """Convert a Research API video object into the common normalized shape."""
    vid = str(item.get("id", ""))
    handle = item.get("username", "")
    voice = (item.get("voice_to_text") or "").strip()
    desc = (item.get("video_description") or "").strip()
    return {
        "external_id": vid,
        "account_handle": handle,
        "caption": desc,
        "url": f"https://www.tiktok.com/@{handle}/video/{vid}" if handle and vid else "",
        "transcript": voice or desc,
        "metrics": {
            "views": _parse_int(item.get("view_count")),
            "likes": _parse_int(item.get("like_count")),
            "shares": _parse_int(item.get("share_count")),
            "comments": _parse_int(item.get("comment_count")),
            "duration_seconds": _parse_int(item.get("duration")),
        },
    }


# ---------------------------------------------------------------------------
# Shared persistence path
# ---------------------------------------------------------------------------
def _persist_items(db, items: list, query: str, username: str, mode_label: str) -> dict:
    """Persist a list of provider items as Videos + Cases. Returns a summary."""
    source = _ensure_source(db)
    created: list[dict] = []
    now = datetime.utcnow()

    for item in items:
        if not isinstance(item, dict):
            continue
        # Research API items carry ``view_count``; scraped items carry ``stats``.
        if "view_count" in item or "video_description" in item:
            norm = _normalize_research(item)
            kind = "video"
        else:
            norm = _normalize_scraped(item)
            kind = "scrape_item"

        external_id = norm.get("external_id", "")
        if not external_id:
            continue

        raw = persist_raw(db, "tiktok", kind, external_id, item)
        normalized = {
            "platform": "tiktok",
            "source_id": source.id,
            "raw_payload_id": raw.id,
            "actor": "tiktok-collector",
            **norm,
        }
        outcome = create_video_case(db, normalized)
        created.append({"external_id": external_id, **outcome})

        source.collected += 1
        if outcome["risk_score"] >= 70:
            source.flagged += 1

    source.last_run = now
    db.add(
        ActivityEvent(
            kind="ingest",
            actor="tiktok-collector",
            message=f"TikTok collector fetched {len(created)} videos "
            f"(query={query!r} username={username!r}, mode={mode_label})",
            meta={
                "collected": len(created),
                "query": query,
                "username": username,
                "mode": mode_label,
            },
            created_at=now,
        )
    )
    db.commit()
    return {
        "status": "ok",
        "mode": mode_label,
        "collected": len(created),
        "items": created,
    }


# ---------------------------------------------------------------------------
# WS3 — yt-dlp listing + multimodal pipeline (no TikTokApi, no local model)
# ---------------------------------------------------------------------------
def _ytdlp_list_user_videos(username: str, n: int) -> list[str]:
    """List recent TikTok video URLs for a user via yt-dlp (flat playlist). Returns
    [] on block/timeout/empty. Never raises."""
    import json
    import subprocess
    import sys

    url = f"https://www.tiktok.com/@{username.lstrip('@')}"
    cmd = [
        sys.executable, "-m", "yt_dlp", "--flat-playlist", "--dump-json",
        "--playlist-end", str(max(1, min(int(n or 8), 8))),
        "--no-warnings", "--quiet", url,
    ]
    proxy = env("SCRAPER_PROXY") or env("PLAYWRIGHT_PROXY")
    if proxy:
        # after "yt_dlp" (index 3); Bright Data intercepts HTTPS → skip cert check here only
        cmd[3:3] = ["--proxy", proxy, "--no-check-certificate"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=90, check=False)
    except Exception:  # noqa: BLE001
        return []
    urls: list[str] = []
    for line in (proc.stdout or b"").decode("utf-8", "replace").splitlines():
        try:
            j = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        u = j.get("url") or j.get("webpage_url") or ""
        vid = str(j.get("id") or "")
        if "tiktok.com" in u and "/video/" in u:
            urls.append(u)
        elif vid.isdigit():
            urls.append(f"https://www.tiktok.com/@{username.lstrip('@')}/video/{vid}")
    return urls


def run_authed(username: str, max_results: int = 8) -> dict:
    """yt-dlp path: list a user's recent videos → WS2 multimodal pipeline per video.
    No TikTokApi needed. Anti-ban: capped + randomized delays. Never raises."""
    import random
    import time

    uname = (username or "").strip().lstrip("@")
    if not uname:
        return {"status": "error", "reason": "username required", "collected": 0}
    urls = _ytdlp_list_user_videos(uname, max_results)
    if not urls:
        record(PROVIDER, "fallback", "yt-dlp listing empty/blocked")
        return {"status": "error", "reason": "no videos listed (private/geo/IP-block)", "collected": 0}

    record(PROVIDER, "real", "yt-dlp listing + multimodal")
    cap = max(1, min(int(max_results or 8), 8))
    db = SessionLocal()
    created: list[dict] = []
    try:
        source = _ensure_source(db)
        from app.collectors import ingest_social_video

        for post_url in urls[:cap]:
            res = ingest_social_video(
                db, platform="TikTok", author=uname, post_url=post_url, caption="",
                comments=[], source=source, actor="tiktok-collect",
            )
            created.append({"url": post_url, "case_id": res.get("case_id"),
                            "status": res.get("status"), "risk": res.get("risk_score")})
            time.sleep(random.uniform(3, 8))
        db.commit()
        ok = [c for c in created if c.get("case_id")]
        return {"status": "ok", "mode": "yt-dlp", "collected": len(ok), "items": created}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("tiktok authed collect failed")
        return {"status": "error", "reason": str(exc)[:160], "collected": 0}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def run(query_or_user: str = "", max_results: int = 10) -> dict:
    """Collect TikTok videos for a keyword query or a ``@username``.

    A leading ``@`` (or a bare handle with no spaces) is treated as a username;
    anything else is treated as a keyword query. Never raises — on missing
    dependency/credential returns ``{"status": "disabled", ...}``.
    """
    raw_arg = (query_or_user or "").strip()
    if raw_arg.startswith("@"):
        username, query = raw_arg, ""
    elif raw_arg and " " not in raw_arg and "#" not in raw_arg:
        # A single token with no spaces — treat as a username.
        username, query = raw_arg, ""
    else:
        username, query = "", raw_arg

    max_results = max(1, min(int(max_results or 10), 100))

    # WS3 — yt-dlp authed multimodal path for a @username (no Research API creds).
    if username and not _research_ready() and has_module("yt_dlp"):
        return run_authed(username, max_results)

    db = SessionLocal()
    try:
        if _research_ready():
            return _research_collect(db, query, username, max_results)
        if _playwright_ready():
            return _playwright_collect(db, query, username, max_results)
        reason = _missing_reason()
        record(PROVIDER, "disabled", reason)
        return {"status": "disabled", "reason": reason, "collected": 0}
    except Exception as exc:  # noqa: BLE001 — never crash the app/endpoint
        db.rollback()
        logger.exception("tiktok collector crashed")
        record(PROVIDER, "fallback", f"unexpected error: {exc}")
        return {"status": "error", "reason": str(exc), "collected": 0}
    finally:
        db.close()

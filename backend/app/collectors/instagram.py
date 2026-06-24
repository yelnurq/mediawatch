"""Instagram collector.

Collects media from Instagram and routes it through the shared pipeline helper
to create a ``Video`` + ``Case`` per item.

Two acquisition paths, tried in order:

* **Primary — Meta Graph API** (``httpx``): gated on ``IG_ACCESS_TOKEN`` and
  ``IG_BUSINESS_ID``. Uses the IG Business *Hashtag Search* + *Recent Media* and
  the *Business Discovery* edge (for public ``@handles``) of the Graph API.
  This is the *real* mode.
* **Fallback — Playwright** (lazy ``playwright.sync_api``): scrapes a public
  profile / post page for caption, hashtags, video URL and metrics. Enabled only
  when ``ENABLE_PLAYWRIGHT`` is truthy *and* a Chromium browser is installed.

When neither path is available the collector records ``disabled`` and returns a
graceful summary. Every heavy/optional dependency is imported lazily so the base
image always boots, and the function never raises.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime

from app.capabilities import env, env_flag, has_module, record
from app.collectors import create_video_case, persist_raw
from app.database import SessionLocal
from app.models import ActivityEvent, Source

logger = logging.getLogger("amw.collectors.instagram")

PROVIDER = "collector.instagram"
SOURCE_ID = "src_instagram"
GRAPH_BASE = "https://graph.facebook.com/v19.0"
GRAPH_VERSION_ENV = "IG_GRAPH_VERSION"

_HASHTAG_RE = re.compile(r"#(\w+)", re.UNICODE)


# ---------------------------------------------------------------------------
# Capability reporting
# ---------------------------------------------------------------------------
def mode() -> str:
    """Return ``real`` (Graph API), ``fallback`` (Playwright) or ``disabled``."""
    if has_module("httpx") and env("IG_ACCESS_TOKEN") and env("IG_BUSINESS_ID"):
        return "real"
    if env_flag("ENABLE_PLAYWRIGHT") and has_module("playwright"):
        return "fallback"
    return "disabled"


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
def _ensure_source(db) -> Source:
    src = db.get(Source, SOURCE_ID)
    if not src:
        src = Source(
            id=SOURCE_ID,
            platform="instagram",
            name="Instagram (Meta Graph API)",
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
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return 0


def extract_hashtags(caption: str) -> list[str]:
    """Return a de-duplicated, order-preserving list of hashtags from a caption."""
    if not caption:
        return []
    seen: dict[str, None] = {}
    for tag in _HASHTAG_RE.findall(caption):
        seen.setdefault(tag.lower(), None)
    return list(seen.keys())


def _graph_base() -> str:
    version = env(GRAPH_VERSION_ENV).strip()
    if version:
        version = "v" + version.lstrip("v")
        return f"https://graph.facebook.com/{version}"
    return GRAPH_BASE


def _normalize_graph_item(item: dict, handle: str, source_id: str, raw_id) -> dict:
    """Map a Graph-API media object to the shared ``create_video_case`` schema."""
    caption = item.get("caption", "") or ""
    media_id = item.get("id", "")
    permalink = item.get("permalink", "") or (
        f"https://www.instagram.com/p/{item.get('shortcode', media_id)}/"
    )
    duration = item.get("video_duration") or item.get("duration") or 0
    return {
        "platform": "instagram",
        "external_id": media_id,
        "account_handle": handle or item.get("username", ""),
        "caption": caption,
        "url": permalink,
        "transcript": caption,
        "metrics": {
            "views": _parse_int(
                item.get("video_view_count")
                or item.get("play_count")
                or item.get("impressions")
            ),
            "likes": _parse_int(
                item.get("like_count") or item.get("likes_count")
            ),
            "shares": 0,
            "comments": _parse_int(item.get("comments_count")),
            "duration_seconds": _parse_int(duration),
        },
        "hashtags": extract_hashtags(caption),
        "source_id": source_id,
        "raw_payload_id": raw_id,
        "actor": "instagram-collector",
    }


# ---------------------------------------------------------------------------
# Primary path — Meta Graph API
# ---------------------------------------------------------------------------
def _run_graph(target: str, max_results: int) -> dict:
    """Collect via the Meta Graph API. Returns a summary dict; never raises."""
    try:
        import httpx  # lazy
    except ImportError:
        record(PROVIDER, "disabled", "httpx not installed")
        return {"status": "disabled", "reason": "httpx not installed"}

    token = env("IG_ACCESS_TOKEN")
    business_id = env("IG_BUSINESS_ID")
    base = _graph_base()
    target = (target or "").strip()
    media_fields = (
        "id,caption,permalink,media_type,media_url,timestamp,"
        "like_count,comments_count"
    )

    record(PROVIDER, "real", "meta graph api")
    db = SessionLocal()
    try:
        source = _ensure_source(db)
        created: list[dict] = []
        now = datetime.utcnow()

        with httpx.Client(timeout=30.0) as client:
            if target.startswith("#"):
                items, handle = _graph_hashtag_media(
                    client, base, token, business_id, target.lstrip("#"),
                    media_fields, max_results,
                )
            else:
                items, handle = _graph_business_discovery(
                    client, base, token, business_id, target.lstrip("@"),
                    media_fields, max_results,
                )

        for item in items[:max_results]:
            raw = persist_raw(db, "instagram", "media", item.get("id", ""), item)
            normalized = _normalize_graph_item(item, handle, source.id, raw.id)
            outcome = create_video_case(db, normalized)
            created.append({"external_id": item.get("id", ""), **outcome})
            source.collected += 1
            if outcome["risk_score"] >= 70:
                source.flagged += 1

        source.last_run = now
        db.add(
            ActivityEvent(
                kind="ingest",
                actor="instagram-collector",
                message=f"Instagram Graph API collected {len(created)} items "
                f"(target={target!r})",
                meta={"collected": len(created), "target": target, "mode": "real"},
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
    except Exception as exc:  # noqa: BLE001 — never crash the endpoint
        db.rollback()
        logger.exception("instagram graph collector crashed")
        record(PROVIDER, "fallback", f"graph error: {exc}")
        return {"status": "error", "reason": str(exc), "collected": 0}
    finally:
        db.close()


def _graph_get(client, url: str, params: dict) -> dict:
    """GET a Graph endpoint; return parsed JSON ({} on error)."""
    try:
        resp = client.get(url, params=params)
        data = resp.json()
    except Exception as exc:  # noqa: BLE001 — network / decode
        logger.warning("graph GET failed %s: %s", url, exc)
        return {}
    if isinstance(data, dict) and data.get("error"):
        logger.warning("graph API error: %s", data["error"])
    return data if isinstance(data, dict) else {}


def _graph_hashtag_media(
    client, base, token, business_id, hashtag, media_fields, max_results
) -> tuple[list[dict], str]:
    """Resolve a hashtag id then pull its recent media."""
    search = _graph_get(
        client,
        f"{base}/ig_hashtag_search",
        {"user_id": business_id, "q": hashtag, "access_token": token},
    )
    data = search.get("data") or []
    if not data:
        return [], f"#{hashtag}"
    hashtag_id = data[0].get("id", "")
    if not hashtag_id:
        return [], f"#{hashtag}"
    media = _graph_get(
        client,
        f"{base}/{hashtag_id}/recent_media",
        {
            "user_id": business_id,
            "fields": media_fields,
            "limit": max_results,
            "access_token": token,
        },
    )
    return list(media.get("data") or []), f"#{hashtag}"


def _graph_business_discovery(
    client, base, token, business_id, username, media_fields, max_results
) -> tuple[list[dict], str]:
    """Use the Business Discovery edge to read a public account's recent media."""
    if not username:
        return [], ""
    fields = (
        f"business_discovery.username({username})"
        f"{{username,media.limit({max_results}){{{media_fields}}}}}"
    )
    resp = _graph_get(
        client,
        f"{base}/{business_id}",
        {"fields": fields, "access_token": token},
    )
    bd = resp.get("business_discovery") or {}
    media = (bd.get("media") or {}).get("data") or []
    return list(media), bd.get("username", username)


# ---------------------------------------------------------------------------
# Fallback path — Playwright public scrape
# ---------------------------------------------------------------------------
def _run_playwright(target: str, max_results: int) -> dict:
    """Scrape a public profile/post via Playwright. Returns a summary dict."""
    try:
        from playwright.sync_api import sync_playwright  # lazy
    except ImportError:
        record(PROVIDER, "disabled", "playwright not installed")
        return {"status": "disabled", "reason": "playwright not installed"}

    target = (target or "").strip().lstrip("@")
    if not target:
        record(PROVIDER, "fallback", "no target")
        return {"status": "ok", "mode": "fallback", "collected": 0, "items": []}

    if target.startswith("http"):
        url = target
    elif "/" in target:
        url = f"https://www.instagram.com/{target.strip('/')}/"
    else:
        url = f"https://www.instagram.com/{target}/"

    record(PROVIDER, "fallback", "playwright public scrape")
    db = SessionLocal()
    try:
        scraped = _playwright_scrape(sync_playwright, url, max_results)
        if scraped.get("error"):
            record(PROVIDER, "fallback", f"scrape error: {scraped['error']}")
            return {"status": "error", "reason": scraped["error"], "collected": 0}

        source = _ensure_source(db)
        created: list[dict] = []
        now = datetime.utcnow()

        for item in scraped.get("items", [])[:max_results]:
            raw = persist_raw(
                db, "instagram", "media_scrape", item.get("external_id", ""), item
            )
            caption = item.get("caption", "")
            normalized = {
                "platform": "instagram",
                "external_id": item.get("external_id", ""),
                "account_handle": item.get("handle", target),
                "caption": caption,
                "url": item.get("url", url),
                "transcript": caption,
                "metrics": {
                    "views": _parse_int(item.get("views")),
                    "likes": _parse_int(item.get("likes")),
                    "shares": 0,
                    "comments": _parse_int(item.get("comments")),
                    "duration_seconds": _parse_int(item.get("duration_seconds")),
                },
                "hashtags": extract_hashtags(caption),
                "source_id": source.id,
                "raw_payload_id": raw.id,
                "actor": "instagram-collector",
            }
            outcome = create_video_case(db, normalized)
            created.append({"external_id": item.get("external_id", ""), **outcome})
            source.collected += 1
            if outcome["risk_score"] >= 70:
                source.flagged += 1

        source.last_run = now
        db.add(
            ActivityEvent(
                kind="ingest",
                actor="instagram-collector",
                message=f"Instagram Playwright scrape collected {len(created)} "
                f"items (target={target!r})",
                meta={"collected": len(created), "target": target, "mode": "fallback"},
                created_at=now,
            )
        )
        db.commit()
        return {
            "status": "ok",
            "mode": "fallback",
            "collected": len(created),
            "items": created,
        }
    except Exception as exc:  # noqa: BLE001 — never crash the endpoint
        db.rollback()
        logger.exception("instagram playwright collector crashed")
        record(PROVIDER, "fallback", f"playwright error: {exc}")
        return {"status": "error", "reason": str(exc), "collected": 0}
    finally:
        db.close()


def _playwright_scrape(sync_playwright, url: str, max_results: int) -> dict:
    """Drive a headless browser to extract media from a public IG page.

    Reads Instagram's embedded ``window._sharedData`` / GraphQL JSON when
    present, falling back to ``og:`` meta tags. Returns
    ``{"items": [...]}`` or ``{"error": "..."}``. Never raises.
    """
    import json

    from app.collectors import cookies_from_env, playwright_proxy

    items: list[dict] = []
    try:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True, proxy=playwright_proxy())
            except Exception as exc:  # noqa: BLE001 — browser not installed
                return {"error": f"browser launch failed: {exc}"}
            try:
                context = browser.new_context(
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/120.0 Safari/537.36"
                    ),
                    locale="en-US",
                )
                cookies = cookies_from_env("IG_COOKIES", ".instagram.com")
                if cookies:
                    context.add_cookies(cookies)
                page = context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=30000)

                shared = page.evaluate(
                    "() => window._sharedData ? "
                    "JSON.stringify(window._sharedData) : null"
                )
                if shared:
                    try:
                        items = _parse_shared_data(json.loads(shared), max_results)
                    except (ValueError, KeyError, TypeError):
                        items = []

                if not items:
                    items = _scrape_meta_tags(page, url)
            finally:
                browser.close()
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    return {"items": items}


def _parse_shared_data(shared: dict, max_results: int) -> list[dict]:
    """Extract media items from Instagram's ``_sharedData`` blob (best-effort)."""
    out: list[dict] = []
    entry = (shared.get("entry_data") or {})
    pages = entry.get("ProfilePage") or entry.get("PostPage") or []
    for pg in pages:
        graphql = pg.get("graphql") or {}
        user = graphql.get("user") or {}
        media_node = user.get("edge_owner_to_timeline_media") or {}
        for edge in (media_node.get("edges") or [])[:max_results]:
            node = edge.get("node") or {}
            caption_edges = (node.get("edge_media_to_caption") or {}).get("edges") or []
            caption = ""
            if caption_edges:
                caption = (caption_edges[0].get("node") or {}).get("text", "")
            out.append(
                {
                    "external_id": node.get("id", "") or node.get("shortcode", ""),
                    "handle": user.get("username", ""),
                    "caption": caption,
                    "url": f"https://www.instagram.com/p/{node.get('shortcode', '')}/",
                    "likes": (node.get("edge_liked_by") or {}).get("count", 0),
                    "comments": (node.get("edge_media_to_comment") or {}).get("count", 0),
                    "views": node.get("video_view_count", 0),
                    "duration_seconds": int(node.get("video_duration", 0) or 0),
                }
            )
        # A single PostPage often holds the post under shortcode_media.
        post = graphql.get("shortcode_media")
        if post and not out:
            caption_edges = (post.get("edge_media_to_caption") or {}).get("edges") or []
            caption = ""
            if caption_edges:
                caption = (caption_edges[0].get("node") or {}).get("text", "")
            owner = post.get("owner") or {}
            out.append(
                {
                    "external_id": post.get("id", "") or post.get("shortcode", ""),
                    "handle": owner.get("username", ""),
                    "caption": caption,
                    "url": f"https://www.instagram.com/p/{post.get('shortcode', '')}/",
                    "likes": (post.get("edge_media_preview_like") or {}).get("count", 0),
                    "comments": (post.get("edge_media_to_parent_comment") or {}).get(
                        "count", 0
                    ),
                    "views": post.get("video_view_count", 0),
                    "duration_seconds": int(post.get("video_duration", 0) or 0),
                }
            )
    return out


def _scrape_meta_tags(page, url: str) -> list[dict]:
    """Last-resort extraction from Open Graph meta tags on the page."""
    def _meta(prop: str) -> str:
        try:
            el = page.query_selector(f'meta[property="{prop}"]')
            return el.get_attribute("content") if el else ""
        except Exception:  # noqa: BLE001
            return ""

    caption = _meta("og:title") or _meta("og:description")
    if not caption:
        return []
    return [
        {
            "external_id": url.rstrip("/").rsplit("/", 1)[-1] or url,
            "handle": "",
            "caption": caption,
            "url": url,
            "likes": 0,
            "comments": 0,
            "views": 0,
            "duration_seconds": 0,
        }
    ]


# ---------------------------------------------------------------------------
# WS3 — authenticated multimodal collection (instagrapi sessionid)
# ---------------------------------------------------------------------------
def _ig_client():
    """Build an instagrapi Client authed by sessionid (NO re-login — re-login
    triggers checkpoints). Persists settings to /app/data/ig_session.json and loads
    them first on later runs. Returns (client, None) or (None, reason). Secrets are
    read from ENV only and never logged."""
    try:
        from instagrapi import Client  # type: ignore
    except ImportError:
        return None, "instagrapi not installed"
    import os

    sessionid = env("INSTAGRAM_SESSIONID")
    if not sessionid:
        return None, "INSTAGRAM_SESSIONID not set"

    cl = Client()
    cl.delay_range = [3, 8]
    proxy = env("SCRAPER_PROXY")
    if proxy:
        try:
            cl.set_proxy(proxy)
            # Bright Data intercepts HTTPS — disable cert verify ONLY on this client's
            # proxied sessions (scoped, never global).
            import urllib3

            urllib3.disable_warnings()
            for _sess in (getattr(cl, "private", None), getattr(cl, "public", None)):
                try:
                    if _sess is not None:
                        _sess.verify = False
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            pass

    settings_path = "/app/data/ig_session.json"
    try:
        os.makedirs("/app/data", exist_ok=True)
    except Exception:  # noqa: BLE001
        pass

    loaded = False
    try:
        if os.path.exists(settings_path):
            cl.load_settings(settings_path)
            loaded = True
    except Exception:  # noqa: BLE001
        loaded = False

    try:
        if not loaded:
            cl.login_by_sessionid(sessionid)
            cl.dump_settings(settings_path)
        else:
            try:
                cl.get_timeline_feed()  # cheap liveness probe
            except Exception:  # noqa: BLE001 — saved session dead → re-seed from sessionid
                cl.login_by_sessionid(sessionid)
                cl.dump_settings(settings_path)
    except Exception as exc:  # noqa: BLE001 — ChallengeRequired / LoginRequired etc.
        return None, f"auth_failed:{type(exc).__name__}"
    return cl, None


def run_authed(username: str, max_results: int = 8) -> dict:
    """instagrapi path: list a user's recent VIDEO posts → run each through the WS2
    multimodal pipeline (+ comments + discovery frontier). Anti-ban: capped + randomized
    delays. Never raises; secrets never logged."""
    import random
    import time

    cl, reason = _ig_client()
    if cl is None:
        record(PROVIDER, "fallback" if reason.startswith("auth_failed") else "disabled", reason)
        return {"status": "auth_failed" if reason.startswith("auth_failed") else "disabled",
                "reason": reason, "collected": 0}

    record(PROVIDER, "real", "instagrapi sessionid")
    uname = (username or "").strip().lstrip("@")
    cap = max(1, min(int(max_results or 8), 8))
    db = SessionLocal()
    created: list[dict] = []
    try:
        source = _ensure_source(db)
        from app.collectors import ingest_social_video

        try:
            user_id = cl.user_id_from_username(uname)
            medias = cl.user_medias(user_id, amount=cap)
        except Exception as exc:  # noqa: BLE001
            return {"status": "error", "reason": f"list_failed:{type(exc).__name__}", "collected": 0}

        for m in medias:
            if int(getattr(m, "media_type", 0) or 0) != 2:  # 2 = video / reel
                continue
            code = getattr(m, "code", "") or ""
            post_url = f"https://www.instagram.com/p/{code}/" if code else ""
            caption = getattr(m, "caption_text", "") or ""
            try:
                comments = [
                    {"author": getattr(getattr(c, "user", None), "username", ""),
                     "text": getattr(c, "text", "")}
                    for c in cl.media_comments(m.pk, amount=15)
                ]
            except Exception:  # noqa: BLE001
                comments = []
            res = ingest_social_video(
                db, platform="Instagram", author=uname, post_url=post_url, caption=caption,
                comments=comments,
                views=int(getattr(m, "play_count", 0) or getattr(m, "view_count", 0) or 0),
                likes=int(getattr(m, "like_count", 0) or 0),
                source=source, actor="ig-collect",
            )
            created.append({"url": post_url, "case_id": res.get("case_id"),
                            "status": res.get("status"), "risk": res.get("risk_score")})
            time.sleep(random.uniform(3, 8))

        db.commit()
        ok = [c for c in created if c.get("case_id")]
        return {"status": "ok", "mode": "instagrapi", "collected": len(ok), "items": created}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("instagram authed collect failed")
        return {"status": "error", "reason": str(exc)[:160], "collected": 0}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def run(target: str = "", max_results: int = 10) -> dict:
    """Collect Instagram media for ``target`` (a ``@handle`` or ``#hashtag``).

    Tries the Graph API first (real), then Playwright (fallback). Returns a
    summary dict; on no available path returns ``{"status": "disabled", ...}``.
    Never raises.
    """
    max_results = max(1, min(int(max_results or 10), 50))

    if has_module("httpx") and env("IG_ACCESS_TOKEN") and env("IG_BUSINESS_ID"):
        return _run_graph(target, max_results)

    if env_flag("ENABLE_PLAYWRIGHT") and has_module("playwright"):
        return _run_playwright(target, max_results)

    reason = (
        "IG_ACCESS_TOKEN/IG_BUSINESS_ID not set and Playwright fallback "
        "disabled (set ENABLE_PLAYWRIGHT=true with playwright installed)"
    )
    record(PROVIDER, "disabled", reason)
    return {"status": "disabled", "reason": reason}

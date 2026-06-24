"""Shared collector infrastructure.

This package hosts the social-media collectors (YouTube / Telegram / Instagram /
TikTok). The helpers here are the *only* coupling point between a collector and
the rest of the platform:

* ``persist_raw``        — store the verbatim provider response.
* ``create_video_case``  — turn a normalized item into a Video + a pipeline Case.

The logic mirrors ``app/ingestion.py`` so freshly collected items flow through
the same analysis pipeline and connect into the same investigation graph.
"""
from __future__ import annotations

import logging
from datetime import datetime

from app.models import (
    Account,
    ActivityEvent,
    Case,
    CaseEntity,
    Entity,
    Video,
)
from app.models_collect import CollectedVideo, RawPayload
from app.pipeline import analyze

logger = logging.getLogger("amw.collectors")


# ---------------------------------------------------------------------------
# Raw payload persistence
# ---------------------------------------------------------------------------
def persist_raw(db, platform: str, kind: str, external_id: str, payload: dict) -> RawPayload:
    """Store a verbatim provider payload and return the row (flushed, not committed)."""
    row = RawPayload(
        platform=platform,
        kind=kind,
        external_id=str(external_id or ""),
        payload=payload if isinstance(payload, dict) else {"value": payload},
        fetched_at=datetime.utcnow(),
    )
    db.add(row)
    db.flush()
    return row


# ---------------------------------------------------------------------------
# Id helpers
# ---------------------------------------------------------------------------
def _next_index(db, model, prefix: str) -> int:
    rows = db.query(model.id).filter(model.id.like(f"{prefix}%")).all()
    mx = -1
    for (rid,) in rows:
        try:
            mx = max(mx, int(str(rid).replace(prefix, "")))
        except (ValueError, TypeError):
            continue
    return mx + 1


def _ensure_collector_account(db, platform: str, handle: str) -> Account:
    """Reuse an existing account for ``handle`` on ``platform`` or create one."""
    handle = (handle or "").strip() or f"{platform}_collector"
    username = handle.lstrip("@")
    acc = (
        db.query(Account)
        .filter(Account.platform == platform, Account.username == username)
        .first()
    )
    if acc:
        return acc
    acc_id = f"acc_{platform}_{username}"[:120]
    if db.get(Account, acc_id):
        return db.get(Account, acc_id)
    acc = Account(
        id=acc_id,
        username=username,
        display_name=handle,
        platform=platform,
        followers=0,
        avg_risk=0.0,
        verified=False,
        bio=f"Auto-created from {platform} collector",
    )
    db.add(acc)
    db.flush()
    return acc


# ---------------------------------------------------------------------------
# Video + Case creation
# ---------------------------------------------------------------------------
def playwright_proxy():
    """Proxy config for Playwright from PLAYWRIGHT_PROXY env (residential proxy
    helps bypass datacenter-IP blocks). Returns None if unset."""
    import os

    srv = os.getenv("PLAYWRIGHT_PROXY", "").strip()
    return {"server": srv} if srv else None


def cookies_from_env(env_name: str, domain: str) -> list[dict]:
    """Parse a raw 'k=v; k2=v2' cookie string from env into Playwright cookies.
    Lets the analyst paste a logged-in session to bypass login walls."""
    import os

    raw = os.getenv(env_name, "").strip()
    out: list[dict] = []
    for part in raw.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip():
                out.append({"name": k.strip(), "value": v.strip(), "domain": domain, "path": "/"})
    return out


def _link_influencers(db, *, case_id, account, text, case_risk, now) -> list[dict]:
    """Link watchlist influencers (status='watchlist') that posted or are mentioned
    in this content to ``case_id``.

    The edge is persisted as an ``ActivityEvent`` (kind='influencer_link') — no new
    table. The influencer's ``avg_risk`` is nudged upward toward the content risk.
    Returns the list of linked influencers. Never raises.
    """
    out: list[dict] = []
    try:
        watch = db.query(Account).filter(Account.status == "watchlist").all()
    except Exception:  # noqa: BLE001 — status column may be absent on very old DBs
        return out
    if not watch:
        return out

    lowered = (text or "").lower()
    poster = (getattr(account, "username", "") or "").lower().lstrip("@")
    for inf in watch:
        uname = (inf.username or "").lower().lstrip("@")
        if not uname:
            continue
        posted = bool(poster) and poster == uname
        mentioned = f"@{uname}" in lowered
        if not (posted or mentioned):
            continue
        relation = "influencer_posted" if posted else "influencer_promoted"
        confidence = 0.95 if posted else 0.7
        # Nudge influencer risk toward the content risk (monotonic — only rises).
        try:
            blended = 0.7 * (inf.avg_risk or 0.0) + 0.3 * (case_risk or 0.0)
            inf.avg_risk = round(min(100.0, max(inf.avg_risk or 0.0, blended)), 1)
        except Exception:  # noqa: BLE001
            pass
        db.add(
            ActivityEvent(
                kind="influencer_link",
                actor=inf.username,
                case_id=case_id,
                message=f"Influencer @{inf.username} ({inf.followers} подписчиков) "
                f"{relation} → {case_id} (риск {case_risk})",
                meta={
                    "account_id": inf.id, "relation_type": relation,
                    "followers": inf.followers, "platform": inf.platform,
                    "confidence": confidence, "risk": case_risk, "avg_risk": inf.avg_risk,
                },
                created_at=now,
            )
        )
        out.append({
            "influencer": inf.username, "account_id": inf.id, "relation": relation,
            "followers": inf.followers, "confidence": confidence,
        })
        logger.info("Influencer @%s %s %s (risk %s)", inf.username, relation, case_id, case_risk)
    return out


def check_licensed(db, username: str, platform: str = "") -> dict | None:
    """Return license metadata if the author is a LICENSED & currently-VALID entity
    (Account.status='licensed' and license_valid_until >= today), else None.

    Licensed authors are excluded from violation scoring but KEPT as graph nodes
    (standing rule: a licensed advertiser linking to casino still needs edges)."""
    try:
        from datetime import date as _date

        from sqlalchemy import func as _func

        from app.models import Account
    except Exception:  # noqa: BLE001
        return None
    uname = (username or "").strip().lstrip("@").lower()
    if not uname:
        return None
    try:
        acc = (
            db.query(Account)
            .filter(Account.status == "licensed", _func.lower(Account.username) == uname)
            .first()
        )
    except Exception:  # noqa: BLE001 — license columns absent on a very old DB
        return None
    if acc is None:
        return None
    valid_until = getattr(acc, "license_valid_until", None)
    if valid_until is not None and valid_until < _date.today():
        return None  # license expired/suspended → process as a potential violation
    return {
        "license_no": getattr(acc, "license_no", "") or "",
        "license_issuer": getattr(acc, "license_issuer", "") or "",
        "license_valid_until": valid_until.isoformat() if valid_until else "",
        "license_source": getattr(acc, "license_source", "") or "",
    }


def ingest_social_video(
    db, *, platform: str, author: str, post_url: str, caption: str = "",
    comments: list | None = None, views: int = 0, likes: int = 0, source=None,
    actor: str = "social-collect",
) -> dict:
    """Download ONE social video by URL and run it through the WS2 multimodal
    pipeline (``routers.media._process_media``) — real ASR/Vision/OCR, no re-score.
    Then attach top comments (reuse ``Comment``) and feed any ``t.me`` references
    from caption+comments into the WS1 discovery frontier. Dedups on post URL.

    Reuses everything; never raises. Returns the ``_process_media`` result (or a
    ``skipped``/``error`` dict)."""
    import re as _re

    comments = comments or []
    if not post_url:
        return {"status": "error", "reason": "post_url required"}
    # Dedup on (platform, post) — Video.url stores the post URL.
    try:
        if db.query(Video).filter(Video.url == post_url).first() is not None:
            return {"status": "skipped", "reason": "already collected", "url": post_url}
    except Exception:  # noqa: BLE001
        pass

    try:
        from app.providers import media_fetch
        from app.routers.media import _process_media
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "reason": f"pipeline import failed: {exc}"}

    if not media_fetch.is_fetchable(post_url):
        return {"status": "skipped", "reason": "url not fetchable", "url": post_url}
    data = media_fetch.download(post_url, max_seconds=180, max_mb=50)
    if not data:
        return {"status": "error", "reason": "download failed (private/geo/IP-block/timeout)",
                "url": post_url}

    res = _process_media(
        db, data=data, filename="video.mp4", content_type="video/mp4", platform=platform,
        username=author, caption=caption, views=views, likes=likes, media_url=post_url,
        source=source, actor=actor,
    )
    case_id = res.get("case_id")

    # Top comments → Comment rows (reuse existing model).
    if case_id and comments:
        try:
            for c in comments[:20]:
                body = (c.get("text") if isinstance(c, dict) else str(c)) or ""
                if body.strip():
                    db.add(Comment(
                        case_id=case_id,
                        author=(c.get("author") if isinstance(c, dict) else "") or "commenter",
                        body=body[:1000],
                    ))
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()

    # Cross-platform snowball: t.me references in caption+comments → discovery frontier.
    try:
        from app.collectors import telegram as _tg

        blob = (caption or "") + "\n" + "\n".join(
            (c.get("text") if isinstance(c, dict) else str(c)) or "" for c in comments
        )
        links = _re.findall(r"(?:https?://)?t\.me/[A-Za-z0-9_+./-]+", blob)
        ents = [{"type": "url", "value": (l if l.startswith("http") else "https://" + l)} for l in links]
        if ents:
            _tg._queue_candidates(db, f"{platform}:{author}", ents, None)
            db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()

    return res


def create_video_case(db, normalized: dict) -> dict:
    """Insert a Video and run ``pipeline.analyze`` to create a Case.

    ``normalized`` keys:
        platform, external_id, account_handle, caption/title, url, transcript,
        metrics (dict with views/likes/shares/duration_seconds), source_id (opt),
        raw_payload_id (opt).

    Returns ``{"video_id", "case_id", "risk_score"}``. Flushes but does not commit
    (the caller owns the transaction).
    """
    now = datetime.utcnow()
    _PLAT = {"youtube": "YouTube", "instagram": "Instagram", "tiktok": "TikTok",
             "telegram": "Telegram", "vk": "VK", "ok": "OK"}
    platform = normalized.get("platform", "unknown")
    platform = _PLAT.get(platform.lower(), platform)
    handle = normalized.get("account_handle", "")
    metrics = normalized.get("metrics") or {}
    transcript = (normalized.get("transcript") or "").strip()
    caption = (normalized.get("caption") or normalized.get("title") or "").strip()

    # Guard against login-wall / meta-only scrapes: if we only captured a generic
    # profile title (no real post content), do NOT fabricate a case.
    _GENERIC = (
        "instagram photos and videos", "• instagram", "make your day",
        "tiktok - make your day", "watch the latest", "log in", "see posts",
    )
    _cap_l = caption.lower()
    if not transcript and (len(caption) < 25 or any(g in _cap_l for g in _GENERIC)):
        return {
            "video_id": None, "case_id": None, "risk_score": 0, "skipped": True,
            "reason": "контент недоступен (логин-стена/блокировка площадки) — кейс не создан",
        }

    # Pipeline analyses the transcript; fall back to the caption when no captions.
    analysis_text = transcript or caption or "(no transcript available)"

    account = _ensure_collector_account(db, platform, handle)

    vidx = _next_index(db, Video, "vid_")
    vid_id = f"vid_{vidx:03d}"
    while db.get(Video, vid_id):
        vidx += 1
        vid_id = f"vid_{vidx:03d}"

    title = caption[:120] or f"{platform} item {normalized.get('external_id', '')}"[:120]
    video = Video(
        id=vid_id,
        title=title,
        platform=platform,
        url=normalized.get("url", ""),
        duration_seconds=int(metrics.get("duration_seconds", 0) or 0),
        views=int(metrics.get("views", 0) or 0),
        likes=int(metrics.get("likes", 0) or 0),
        shares=int(metrics.get("shares", 0) or 0),
        transcript=analysis_text,
        analysis_status="analyzed",
        account_id=account.id,
        campaign_id=None,
        source_id=normalized.get("source_id"),
    )
    db.add(video)
    db.flush()

    result = analyze(
        {
            "id": vid_id,
            "title": title,
            "transcript": analysis_text,
            "duration_seconds": video.duration_seconds,
            "views": video.views,
            "author": account.username,
        }
    )

    # Context-aware re-assessment via OpenAI: эвристика по ключевым словам не
    # отличает разоблачение мошенничества от рекламы. assess() понимает контекст
    # и честно ставит «без признаков мошенничества» для образовательного/анти-фрод
    # контента. Кэш+бюджет уже ограничивают расходы.
    try:
        from app.providers import openai_llm

        if openai_llm.available():
            a = openai_llm.assess(f"{title}\n{analysis_text}")
            if a.get("mode") == "real":
                result.category = a["category"]
                result.risk_score = a["risk"]
                result.severity = a["severity"]
                result.summary = a.get("summary") or result.summary
                result.indicators = [
                    {"name": i, "category": a["category"], "channel": "speech",
                     "severity": a["severity"], "matched_phrases": []}
                    for i in (a.get("indicators") or [])
                ]
                if not a.get("is_fraud"):
                    result.risk_score = min(result.risk_score, 20.0)
                    result.severity = "low"
                    result.priority = "P4"
                    result.breakdown = {k: result.risk_score for k in result.breakdown}
                    result.risk_factors = []
                    result.recommendations = [
                        "Признаков финансового мошенничества не обнаружено."
                    ]
                    result.verdict = ("ВЕРДИКТ: НИЗКИЙ РИСК — признаки финансового мошенничества "
                                      "не обнаружены. " + (a.get("summary") or ""))
                else:
                    result.verdict = (f"ВЕРДИКТ: {result.severity.upper()} РИСК — "
                                      f"«{result.category}». " + (a.get("summary") or ""))
    except Exception:  # noqa: BLE001
        pass

    # Собранное видео: нет покадрового OCR / визуальных объектов / аудио-маркеров
    # (анализировали только заголовок и транскрипт) — не выдумываем их.
    result.ocr_evidence = []
    result.detected_objects = []
    result.audio_markers = []

    # Known charged/fined KZ influencer handle in the content → fixed risk bump.
    try:
        from app.risk_engine import known_handle_boost

        _boost, _handles = known_handle_boost(analysis_text)
        if _boost:
            result.risk_score = min(100.0, (result.risk_score or 0.0) + _boost)
            result.severity = (
                "critical" if result.risk_score >= 85 else
                "high" if result.risk_score >= 70 else
                "medium" if result.risk_score >= 45 else "low"
            )
            result.risk_factors = list(getattr(result, "risk_factors", []) or []) + [
                {"channel": "network", "weight": "high",
                 "detail": f"Упоминание влиятельного лица из чёрного списка АФМ: "
                           f"{', '.join(_handles)} (+{int(_boost)} к риску)"}
            ]
    except Exception:  # noqa: BLE001
        pass

    # URL-shortener link in the content (hides the fraud funnel destination) → risk bump.
    try:
        from app.risk_engine import shortener_boost

        _sb, _doms = shortener_boost(analysis_text)
        if _sb:
            result.risk_score = min(100.0, (result.risk_score or 0.0) + _sb)
            result.risk_factors = list(getattr(result, "risk_factors", []) or []) + [
                {"channel": "network", "weight": "medium",
                 "detail": f"Сокращённая ссылка (обфускация воронки мошенничества): "
                           f"{', '.join(_doms)} (+{int(_sb)} к риску)"}
            ]
    except Exception:  # noqa: BLE001
        pass

    # Deterministic severity from the final risk score — overrides the LLM, which
    # returns "high" even at risk 85 (so critical cases were never surfaced).
    _rs = result.risk_score or 0
    result.severity = (
        "critical" if _rs >= 85 else "high" if _rs >= 70 else "medium" if _rs >= 50 else "low"
    )

    # WS4 — лицензированный/официальный рекламодатель: НЕ фиксируем нарушение
    # (риск ≤20, severity low, кейс закрыт, исключён из счётчиков/алертов), но узел
    # аккаунта/кейса и связи в графе СОХРАНЯЕМ (стандарт разведки).
    _case_status = "open"
    _lic = check_licensed(db, account.username, platform)
    if _lic:
        result.risk_score = min(result.risk_score or 0.0, 20.0)
        result.severity = "low"
        result.priority = "P4"
        result.risk_factors = []
        result.recommendations = [
            "Лицензированный рекламодатель — нарушение не фиксируется; узел сохранён в графе."
        ]
        result.verdict = (
            f"ЛЕГАЛЬНО — лицензировано (№{_lic['license_no']}, {_lic['license_issuer']}). "
            + (result.verdict or "")
        ).strip()
        _case_status = "closed"

    cidx = db.query(Case).count()
    case_id = f"CASE-{now.year}-{cidx:04d}"
    while db.get(Case, case_id):
        cidx += 1
        case_id = f"CASE-{now.year}-{cidx:04d}"

    case = Case(
        id=case_id,
        video_id=vid_id,
        risk_score=result.risk_score,
        confidence=result.confidence,
        category=result.category,
        status=_case_status,
        priority=result.priority,
        severity=result.severity,
        summary=result.summary,
        verdict=result.verdict,
        risk_speech=result.breakdown.get("speech", 0.0),
        risk_audio=result.breakdown.get("audio", 0.0),
        risk_ocr=result.breakdown.get("ocr", 0.0),
        risk_visual=result.breakdown.get("visual", 0.0),
        risk_metadata=result.breakdown.get("metadata", 0.0),
        risk_network=result.breakdown.get("network", 0.0),
        timeline=result.timeline,
        ocr_evidence=result.ocr_evidence,
        detected_objects=result.detected_objects,
        risk_factors=result.risk_factors,
        recommendations=result.recommendations,
        subtitles=result.subtitles,
        audio_markers=result.audio_markers,
        indicators=result.indicators,
        analyst_verdict="unreviewed",
        source_id=normalized.get("source_id"),
        created_at=now,
    )
    db.add(case)
    db.flush()

    # Link extracted entities (reuse existing pool, create when missing).
    for ent in getattr(result, "entities", []) or []:
        etype = ent.get("type")
        evalue = ent.get("value")
        if not etype or not evalue:
            continue
        entity = (
            db.query(Entity)
            .filter(Entity.type == etype, Entity.value == evalue)
            .first()
        )
        if not entity:
            ent_id = f"ent_{etype}_{abs(hash(evalue)) % 10_000_000}"
            entity = db.get(Entity, ent_id)
            if not entity:
                entity = Entity(
                    id=ent_id,
                    type=etype,
                    value=evalue,
                    risk=float(ent.get("risk", 50.0) or 0.0),
                )
                db.add(entity)
                db.flush()
        else:
            entity.last_seen = now
        db.add(CaseEntity(case_id=case_id, entity_id=entity.id, timestamp_seconds=0))

    # Persist the normalized collected row.
    db.add(
        CollectedVideo(
            platform=platform,
            external_id=str(normalized.get("external_id", "")),
            account_handle=handle,
            caption=caption,
            url=normalized.get("url", ""),
            metrics=metrics,
            transcript=transcript,
            raw_payload_id=normalized.get("raw_payload_id"),
            ingested_at=now,
        )
    )

    db.add(
        ActivityEvent(
            kind="ingest",
            actor=normalized.get("actor", "collector"),
            case_id=case_id,
            message=f"Collected {platform} item {normalized.get('external_id', '')} "
            f"(@{account.username}) → {case_id} risk {result.risk_score}",
            meta={"risk": result.risk_score, "category": result.category, "platform": platform},
            created_at=now,
        )
    )

    # Influencer intelligence: connect any watchlist influencer that posted or is
    # mentioned in this content to the case (persisted as an ActivityEvent edge).
    influencer_links = _link_influencers(
        db, case_id=case_id, account=account,
        text=f"{title}\n{analysis_text}", case_risk=result.risk_score, now=now,
    )

    return {
        "video_id": vid_id, "case_id": case_id, "risk_score": result.risk_score,
        "influencer_links": influencer_links,
    }

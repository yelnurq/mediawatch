"""Telegram channel collector built on Telethon.

This collector pulls public/private channel intelligence — channel metadata,
recent messages, attached media metadata, forward provenance and reaction
counts — and persists the raw payload plus normalized entities into the
investigation store.

Activation is gated on Telethon being installed *and* the Telegram API
credentials (``TELEGRAM_API_ID`` / ``TELEGRAM_API_HASH``) being present. When
anything is missing the collector records itself as ``disabled`` via the
capability registry and returns a graceful, non-raising result so the base
image keeps booting.

All heavy / optional imports (Telethon) are performed lazily inside the
functions. Telethon is fully async, so a small ``asyncio`` runner bridges it to
the synchronous ``run()`` entry point expected by the collector router.

Register this collector in ``app/routers/collectors.py``.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from datetime import datetime, timezone
from typing import Any

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.collectors.telegram")

PROVIDER = "collector.telegram"

# Default KZ fraud channels for scheduled monitoring. Override with the
# TELEGRAM_TARGET_CHANNELS env var (comma-separated handles).
TARGET_CHANNELS = [
    "@top_casino_kz",
    "@pin_up_kz",
    "@official1xbetkz",
    # Expansion — verified valid via get_entity (7 of 10 candidates, incl
    # @CasinoGoldenStarKZ/@mostbet_kz, were invalid/dead usernames):
    "@mostbet_kaz",
    "@leonbet_kz",
    "@olimpbet_kz",
    # Operator-confirmed real fraud channel (resolved 2026-06-22: 3757 subs,
    # "«Қора» интертеймэнт" — deposit-pyramid: "вложи 2000-3000₸ → получи 140.000₸",
    # fake balance top-up screenshots, shorturl.at lures).
    "@qaisar_qora_kaisar_kora",
]


def target_channels() -> list[str]:
    """Channels the scheduled collector monitors (env override wins)."""
    raw = env("TELEGRAM_TARGET_CHANNELS")
    if raw:
        return [c.strip() for c in raw.split(",") if c.strip()]
    return list(TARGET_CHANNELS)


# ---------------------------------------------------------------------------
# Capability detection
# ---------------------------------------------------------------------------
def mode() -> str:
    """Return ``real`` when Telethon + credentials are available else ``disabled``."""
    if not has_module("telethon"):
        return "disabled"
    if not (env("TELEGRAM_API_ID") and env("TELEGRAM_API_HASH")):
        return "disabled"
    return "real"


def _missing_reason() -> str:
    if not has_module("telethon"):
        return "telethon not installed"
    if not env("TELEGRAM_API_ID") or not env("TELEGRAM_API_HASH"):
        return "TELEGRAM_API_ID / TELEGRAM_API_HASH not configured"
    return ""


# ---------------------------------------------------------------------------
# Persistence (raw payload + normalized entities) in a single transaction.
# ---------------------------------------------------------------------------
def _persist(external_id: str, raw_payload: dict, entities: list[dict]) -> dict:
    """Persist the raw payload via the shared helper and the normalized entities.

    Opens a single ``SessionLocal`` transaction (the shared ``persist_raw``
    flushes but does not commit, leaving the transaction to the caller — us).
    All DB usage is guarded so a missing / locked DB never crashes the
    collector; on any failure we roll back and report zero persistence.

    Returns ``{"raw_id": int|None, "entities_persisted": int}``.
    """
    result = {"raw_id": None, "entities_persisted": 0}
    try:
        from sqlalchemy import select

        from app.collectors import persist_raw  # shared infra helper
        from app.database import SessionLocal
        from app.models import Entity
    except Exception:  # pragma: no cover - infra/DB not present
        logger.debug("collectors/DB layer unavailable; skipping persistence")
        return result

    db = None
    try:
        db = SessionLocal()

        # Raw payload — shared helper signature is
        # persist_raw(db, platform, kind, external_id, payload).
        try:
            row = persist_raw(db, "telegram", "channel", external_id, raw_payload)
            result["raw_id"] = getattr(row, "id", None)
        except Exception:  # pragma: no cover
            logger.exception("persist_raw failed")

        # Normalized entities — upsert against the existing entities pool.
        written = 0
        for ent in entities:
            etype = str(ent.get("type") or "").strip()
            value = str(ent.get("value") or "").strip()
            if not etype or not value:
                continue
            existing = db.scalar(
                select(Entity).where(Entity.type == etype, Entity.value == value)
            )
            if existing is None:
                ent_id = f"ent_{etype}_{abs(hash(value)) % 10_000_000}"
                if db.get(Entity, ent_id) is None:
                    db.add(
                        Entity(
                            id=ent_id,
                            type=etype,
                            value=value,
                            risk=float(ent.get("risk", 0.0) or 0.0),
                        )
                    )
                    written += 1
        try:
            result["candidates_queued"] = _queue_candidates(
                db, external_id, entities, result.get("raw_id")
            )
        except Exception:  # noqa: BLE001
            logger.exception("queue candidates failed")
        db.commit()
        result["entities_persisted"] = written
    except Exception:  # pragma: no cover
        logger.exception("telegram persistence failed")
        if db is not None:
            try:
                db.rollback()
            except Exception:
                pass
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass
    return result


# ---------------------------------------------------------------------------
# Discovery frontier — queue newly-mentioned channels/users for operator triage
# ---------------------------------------------------------------------------
def _queue_candidates(db, source_channel: str, entities: list[dict], raw_id) -> int:
    """Поставить новые telegram-каналы/пользователи из поста в очередь обнаружения.

    Дедуп по value: повторное упоминание увеличивает mention_count, а не плодит
    строки (часто упоминаемые = выше приоритет). Пропускаем сам собираемый канал и
    уже известные цели/аккаунты. Никогда не бросает. Возвращает число НОВЫХ кандидатов."""
    from datetime import datetime as _dt

    try:
        from app.database import engine
        from app.models import Account, Entity
        from app.models_ops import DiscoveryCandidate

        DiscoveryCandidate.__table__.create(bind=engine, checkfirst=True)
    except Exception:  # noqa: BLE001
        return 0

    src = (source_channel or "").lstrip("@").lower()
    known: set[str] = set()
    try:
        known = {
            (a.username or "").lower()
            for a in db.query(Account).filter(Account.platform == "Telegram").all()
        }
    except Exception:  # noqa: BLE001
        pass
    try:
        known.update(c.lstrip("@").lower() for c in target_channels())
    except Exception:  # noqa: BLE001
        pass

    import re as _re

    try:
        from app.risk_engine import SHORTENER_DOMAINS
    except Exception:  # noqa: BLE001
        SHORTENER_DOMAINS = []

    queued = 0
    seen_now: set[str] = set()
    for ent in entities:
        etype = str(ent.get("type") or "")
        raw_value = str(ent.get("value") or "").strip()
        cand_type: str | None = None
        value: str | None = None
        if etype in ("telegram_channel", "telegram_user"):
            cand_type, value = etype, raw_value
        elif etype in ("url", "telegram_link") and "t.me/" in raw_value.lower():
            # Кросс-промо часто идёт ссылкой t.me/<handle>, а не @упоминанием.
            # Извлекаем хэндл канала (не инвайт t.me/+HASH и не пост t.me/c/..).
            m = _re.search(r"t\.me/(?!\+|joinchat/|c/)([A-Za-z0-9_]{4,32})", raw_value)
            if m:
                cand_type, value = "telegram_channel", m.group(1)
        elif etype in ("url", "telegram_link") and any(s in raw_value.lower() for s in SHORTENER_DOMAINS):
            # Сокращённые ссылки (shorturl.at/bit.ly…) скрывают воронку мошенничества
            # («Қора» постит shorturl.at). Ставим в очередь как lead для раскрытия редиректа.
            cand_type, value = "shortlink", raw_value[:200]
        if not cand_type or not value:
            continue
        handle = value.lstrip("@").lower()
        if not handle or handle == src or handle in known or handle in seen_now:
            continue
        seen_now.add(handle)
        try:
            existing = (
                db.query(DiscoveryCandidate)
                .filter(DiscoveryCandidate.entity_value == value)
                .first()
            )
            if existing is not None:
                existing.mention_count = (existing.mention_count or 1) + 1
                existing.last_seen = _dt.utcnow()
                continue
            ent_row = (
                db.query(Entity).filter(Entity.type == cand_type, Entity.value == value).first()
            )
            db.add(
                DiscoveryCandidate(
                    entity_id=ent_row.id if ent_row else None,
                    entity_type=cand_type,
                    entity_value=value,
                    source_channel=source_channel or "",
                    source_raw_payload_id=raw_id,
                    status="pending",
                    mention_count=1,
                )
            )
            queued += 1
        except Exception:  # noqa: BLE001
            logger.exception("queue candidate failed for %s", value)
    return queued


# ---------------------------------------------------------------------------
# Video + Case creation (mirror of the YouTube/TikTok collectors)
# ---------------------------------------------------------------------------
def _persist_cases(channel_info: dict, messages: list[dict], raw_id: int | None) -> dict:
    """Turn each substantive message into a Video + Case via the shared pipeline.

    Deduplicates on the ``CollectedVideo`` external_id (``{channel}/{msg_id}``)
    so repeated collection runs never create duplicate cases. Commits per message
    so a late failure cannot discard earlier cases. Never raises.

    Returns ``{"cases_created", "high_risk", "skipped", "cases"}``.
    """
    summary = {"cases_created": 0, "high_risk": 0, "skipped": 0, "influencer_links": 0, "cases": []}
    try:
        from app.collectors import create_video_case
        from app.database import SessionLocal
        from app.models_collect import CollectedVideo
    except Exception:  # pragma: no cover - infra/DB not present
        logger.debug("collectors/DB layer unavailable; skipping case creation")
        return summary

    username = channel_info.get("username") or str(channel_info.get("id") or "")
    handle = username or channel_info.get("title") or "telegram_channel"

    db = None
    try:
        db = SessionLocal()
        for msg in messages:
            text = (msg.get("text") or "").strip()
            if len(text) < 12:  # skip empty / media-only / trivially short posts
                summary["skipped"] += 1
                continue
            mid = msg.get("id")
            external_id = f"{username}/{mid}" if username else str(mid)

            exists = (
                db.query(CollectedVideo)
                .filter(
                    CollectedVideo.platform == "Telegram",
                    CollectedVideo.external_id == external_id,
                )
                .first()
            )
            if exists:
                summary["skipped"] += 1
                continue

            reactions = msg.get("reactions") or []
            likes = sum(int(r.get("count", 0) or 0) for r in reactions)
            normalized = {
                "platform": "telegram",
                "external_id": external_id,
                "account_handle": handle,
                "caption": text[:500],
                "url": f"https://t.me/{username}/{mid}" if username else "",
                "transcript": text,
                "metrics": {
                    "views": int(msg.get("views") or 0),
                    "shares": int(msg.get("forwards") or 0),
                    "likes": likes,
                    "duration_seconds": 0,
                },
                "source_id": None,
                "raw_payload_id": raw_id,
                "actor": "telegram-collector",
            }
            try:
                outcome = create_video_case(db, normalized)
                db.commit()
            except Exception:  # pragma: no cover
                logger.exception("create_video_case failed for %s", external_id)
                try:
                    db.rollback()
                except Exception:
                    pass
                continue
            if outcome.get("skipped"):
                summary["skipped"] += 1
                continue
            summary["cases_created"] += 1
            summary["influencer_links"] += len(outcome.get("influencer_links") or [])
            if (outcome.get("risk_score") or 0) >= 70:
                summary["high_risk"] += 1
            summary["cases"].append(outcome)
    except Exception:  # pragma: no cover
        logger.exception("telegram case persistence failed")
        if db is not None:
            try:
                db.rollback()
            except Exception:
                pass
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass
    return summary


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------
def _normalize_entities(channel: dict, messages: list[dict]) -> list[dict]:
    """Derive normalized entities (channels, users, urls, hashtags) from data."""
    out: dict[str, dict] = {}

    def add(etype: str, value: str, risk: float = 0.0) -> None:
        value = (value or "").strip()
        if not value:
            return
        key = f"{etype}:{value}"
        if key not in out:
            out[key] = {"type": etype, "value": value, "risk": risk}

    if channel.get("username"):
        add("telegram_channel", channel["username"])
    if channel.get("title"):
        add("telegram_channel_title", channel["title"])

    for msg in messages:
        sender = msg.get("sender_username")
        if sender:
            add("telegram_user", sender)
        fwd = msg.get("forward") or {}
        if fwd.get("from_channel"):
            add("telegram_channel", fwd["from_channel"])
        if fwd.get("from_user"):
            add("telegram_user", fwd["from_user"])
        for url in msg.get("urls", []) or []:
            add("url", url)
        for tag in msg.get("hashtags", []) or []:
            add("hashtag", tag)
        for mention in msg.get("mentions", []) or []:
            add("telegram_user", mention)

    return list(out.values())


def _extract_text_features(text: str) -> dict:
    """Cheap dependency-free extraction of urls/hashtags/mentions from text."""
    import re

    text = text or ""
    urls = re.findall(r"https?://[^\s)>\]]+", text)
    hashtags = re.findall(r"(?<!\w)#(\w{2,50})", text)
    mentions = re.findall(r"(?<!\w)@(\w{3,32})", text)
    return {
        "urls": urls,
        "hashtags": hashtags,
        "mentions": mentions,
    }


def _to_iso(dt: Any) -> str | None:
    if dt is None:
        return None
    try:
        if isinstance(dt, datetime):
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.isoformat()
        return str(dt)
    except Exception:  # pragma: no cover
        return None


# ---------------------------------------------------------------------------
# Telethon async collection
# ---------------------------------------------------------------------------
async def _collect_async(channel: str, limit: int) -> dict:
    # Lazy heavy import — must stay inside the function.
    from telethon import TelegramClient  # type: ignore
    from telethon.sessions import StringSession  # type: ignore
    from telethon.tl.types import (  # type: ignore
        Channel,
        Chat,
        MessageMediaDocument,
        MessageMediaPhoto,
        User,
    )

    api_id_raw = env("TELEGRAM_API_ID")
    api_hash = env("TELEGRAM_API_HASH")
    session_str = env("TELEGRAM_SESSION")

    try:
        api_id = int(api_id_raw)
    except (TypeError, ValueError):
        return {
            "status": "disabled",
            "reason": "TELEGRAM_API_ID must be an integer",
            "provider": PROVIDER,
        }

    session = StringSession(session_str) if session_str else StringSession()
    client = TelegramClient(session, api_id, api_hash)

    try:
        await client.connect()
        if not await client.is_user_authorized():
            return {
                "status": "disabled",
                "reason": (
                    "Telegram session not authorized. Provide an authorized "
                    "TELEGRAM_SESSION string session."
                ),
                "provider": PROVIDER,
            }

        entity = await client.get_entity(channel)

        # ---- channel info ----
        channel_info: dict[str, Any] = {
            "id": getattr(entity, "id", None),
            "title": getattr(entity, "title", None),
            "username": getattr(entity, "username", None),
            "verified": bool(getattr(entity, "verified", False)),
            "scam": bool(getattr(entity, "scam", False)),
            "fake": bool(getattr(entity, "fake", False)),
            "restricted": bool(getattr(entity, "restricted", False)),
            "type": type(entity).__name__,
        }
        if isinstance(entity, (Channel, Chat)):
            channel_info["broadcast"] = bool(getattr(entity, "broadcast", False))
            channel_info["megagroup"] = bool(getattr(entity, "megagroup", False))

        # Full info for participant/subscriber counts + description.
        try:
            full = await client.get_entity(entity)
            channel_info["participants_count"] = getattr(
                full, "participants_count", None
            )
        except Exception:
            pass
        try:
            from telethon.tl.functions.channels import (  # type: ignore
                GetFullChannelRequest,
            )

            if isinstance(entity, Channel):
                full_req = await client(GetFullChannelRequest(channel=entity))
                fc = full_req.full_chat
                channel_info["participants_count"] = getattr(
                    fc, "participants_count", channel_info.get("participants_count")
                )
                channel_info["description"] = getattr(fc, "about", None)
        except Exception:
            pass

        # ---- messages ----
        messages: list[dict] = []
        async for msg in client.iter_messages(entity, limit=max(1, int(limit))):
            text = msg.message or ""
            features = _extract_text_features(text)

            # media metadata (no download — metadata only)
            media: dict[str, Any] | None = None
            if msg.media is not None:
                if isinstance(msg.media, MessageMediaPhoto):
                    media = {"kind": "photo", "id": getattr(msg.media.photo, "id", None)}
                elif isinstance(msg.media, MessageMediaDocument):
                    doc = msg.media.document
                    media = {
                        "kind": "document",
                        "id": getattr(doc, "id", None),
                        "mime_type": getattr(doc, "mime_type", None),
                        "size": getattr(doc, "size", None),
                    }
                else:
                    media = {"kind": type(msg.media).__name__}

            # forward provenance
            forward: dict[str, Any] | None = None
            fwd = getattr(msg, "fwd_from", None)
            if fwd is not None:
                forward = {
                    "date": _to_iso(getattr(fwd, "date", None)),
                    "from_name": getattr(fwd, "from_name", None),
                    "channel_post": getattr(fwd, "channel_post", None),
                }
                from_id = getattr(fwd, "from_id", None)
                if from_id is not None:
                    try:
                        fwd_entity = await client.get_entity(from_id)
                        if isinstance(fwd_entity, (Channel, Chat)):
                            forward["from_channel"] = getattr(
                                fwd_entity, "username", None
                            ) or getattr(fwd_entity, "title", None)
                        elif isinstance(fwd_entity, User):
                            forward["from_user"] = getattr(
                                fwd_entity, "username", None
                            )
                    except Exception:
                        forward["from_id"] = str(from_id)

            # reactions
            reactions: list[dict] = []
            reactions_obj = getattr(msg, "reactions", None)
            if reactions_obj is not None:
                for r in getattr(reactions_obj, "results", []) or []:
                    emoticon = getattr(getattr(r, "reaction", None), "emoticon", None)
                    reactions.append(
                        {"reaction": emoticon, "count": getattr(r, "count", 0)}
                    )

            # sender
            sender_username = None
            sender_id = getattr(msg, "sender_id", None)
            try:
                sender = await msg.get_sender()
                if sender is not None:
                    sender_username = getattr(sender, "username", None)
            except Exception:
                pass

            messages.append(
                {
                    "id": msg.id,
                    "date": _to_iso(msg.date),
                    "text": text,
                    "views": getattr(msg, "views", None),
                    "forwards": getattr(msg, "forwards", None),
                    "sender_id": sender_id,
                    "sender_username": sender_username,
                    "media": media,
                    "forward": forward,
                    "reactions": reactions,
                    "urls": features["urls"],
                    "hashtags": features["hashtags"],
                    "mentions": features["mentions"],
                }
            )

        return {
            "status": "ok",
            "provider": PROVIDER,
            "channel": channel_info,
            "messages": messages,
            "message_count": len(messages),
        }
    finally:
        try:
            await client.disconnect()
        except Exception:  # pragma: no cover
            pass


def _run_async(coro) -> dict:
    """Run an async coroutine to completion from sync code.

    Handles the case where an event loop is already running (e.g. inside an
    async web worker) by executing the coroutine in a dedicated thread with its
    own loop.
    """
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None

    if running is None:
        return asyncio.run(coro)

    # An event loop is already running in this thread — offload to a worker.
    result: dict = {}
    error: list[BaseException] = []

    def _worker() -> None:
        loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            result.update(loop.run_until_complete(coro))
        except BaseException as exc:  # noqa: BLE001
            error.append(exc)
        finally:
            try:
                loop.close()
            finally:
                asyncio.set_event_loop(None)

    t = threading.Thread(target=_worker, name="telegram-collector", daemon=True)
    t.start()
    t.join()
    if error:
        raise error[0]
    return result


# ---------------------------------------------------------------------------
# Join (operator-gated; anti-ban) — @public or t.me/+HASH invite links
# ---------------------------------------------------------------------------
async def _join_async(channel: str) -> dict:
    """Вступить в канал: @public → JoinChannelRequest; t.me/+HASH (инвайт) →
    ImportChatInviteRequest. Идемпотентно; FloodWaitError возвращается как статус,
    а не падение (анти-бан)."""
    import re

    from telethon import TelegramClient  # type: ignore
    from telethon.errors import (  # type: ignore
        FloodWaitError,
        UserAlreadyParticipantError,
    )
    from telethon.sessions import StringSession  # type: ignore
    from telethon.tl.functions.channels import JoinChannelRequest  # type: ignore
    from telethon.tl.functions.messages import ImportChatInviteRequest  # type: ignore

    api_id_raw = env("TELEGRAM_API_ID")
    api_hash = env("TELEGRAM_API_HASH")
    session_str = env("TELEGRAM_SESSION")
    try:
        api_id = int(api_id_raw)
    except (TypeError, ValueError):
        return {"status": "disabled", "reason": "TELEGRAM_API_ID must be an integer"}

    session = StringSession(session_str) if session_str else StringSession()
    client = TelegramClient(session, api_id, api_hash)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            return {"status": "disabled", "reason": "Telegram session not authorized"}

        ch = (channel or "").strip()
        m = re.search(r"(?:t\.me/\+|t\.me/joinchat/|joinchat/|^\+)([A-Za-z0-9_-]+)", ch)
        invite_hash = m.group(1) if m else None
        try:
            if invite_hash:
                await client(ImportChatInviteRequest(invite_hash))
            else:
                entity = await client.get_entity(ch)
                await client(JoinChannelRequest(entity))
            return {"status": "ok", "channel": ch}
        except UserAlreadyParticipantError:
            return {"status": "already", "channel": ch}
        except FloodWaitError as exc:
            wait = int(getattr(exc, "seconds", 0) or 0)
            logger.warning("join FloodWait %ss for %s", wait, ch)
            return {"status": "flood_wait", "seconds": wait, "channel": ch}
    except Exception as exc:  # noqa: BLE001
        logger.exception("join failed for %s", channel)
        return {"status": "error", "reason": str(exc)[:160]}
    finally:
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001
            pass


def join(channel: str) -> dict:
    """Sync-обёртка вступления в канал. ВСТУПАЕМ ТОЛЬКО ПО РЕШЕНИЮ ОПЕРАТORА —
    массовое авто-вступление = главный триггер бана Telegram."""
    if mode() != "real":
        return {"status": "disabled", "reason": _missing_reason()}
    if not channel:
        return {"status": "error", "reason": "channel is required"}
    try:
        return _run_async(_join_async(channel))
    except Exception as exc:  # noqa: BLE001
        if type(exc).__name__ == "FloodWaitError":
            return {"status": "flood_wait", "seconds": int(getattr(exc, "seconds", 0) or 0)}
        logger.exception("join wrapper failed")
        return {"status": "error", "reason": str(exc)[:160]}


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def run(channel: str, limit: int = 50) -> dict:
    """Collect intelligence from a Telegram ``channel``.

    Returns a dict describing the channel, its recent messages (with media
    metadata, forwards and reactions) and the count of persisted entities.

    Never raises: on a missing dependency / credential it records ``disabled``
    and returns ``{"status": "disabled", "reason": ...}``; on a runtime error it
    returns ``{"status": "error", ...}`` with HTTP-safe content.
    """
    m = mode()
    if m != "real":
        reason = _missing_reason()
        record(PROVIDER, "disabled", reason)
        return {"status": "disabled", "reason": reason, "provider": PROVIDER}

    if not channel:
        record(PROVIDER, "real", "telethon")
        return {
            "status": "error",
            "reason": "channel is required",
            "provider": PROVIDER,
        }

    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 50
    limit = max(1, min(limit, 1000))

    record(PROVIDER, "real", "telethon")

    try:
        result = _run_async(_collect_async(channel, limit))
    except ImportError as exc:  # telethon vanished between detection and use
        record(PROVIDER, "disabled", f"import error: {exc}")
        return {"status": "disabled", "reason": str(exc), "provider": PROVIDER}
    except Exception as exc:  # noqa: BLE001
        # FloodWaitError surfaces here too — report distinctly so the operator
        # backs off instead of hammering Telegram (anti-ban).
        if type(exc).__name__ == "FloodWaitError":
            secs = int(getattr(exc, "seconds", 0) or 0)
            logger.warning("collect FloodWait %ss for %s", secs, channel)
            return {"status": "flood_wait", "seconds": secs, "provider": PROVIDER}
        logger.exception("telegram collection failed for %s", channel)
        return {"status": "error", "reason": str(exc), "provider": PROVIDER}

    if result.get("status") != "ok":
        # disabled/error surfaced from inside the async collector
        if result.get("status") == "disabled":
            record(PROVIDER, "disabled", result.get("reason", ""))
        return result

    channel_info = result.get("channel", {}) or {}
    messages = result.get("messages", []) or []

    external_id = (
        channel_info.get("username")
        or str(channel_info.get("id"))
        or str(channel)
    )
    raw_payload = {
        "channel": channel_info,
        "messages": messages,
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }
    entities = _normalize_entities(channel_info, messages)
    persistence = _persist(external_id, raw_payload, entities)
    cases = _persist_cases(channel_info, messages, persistence.get("raw_id"))

    return {
        "status": "ok",
        "provider": PROVIDER,
        "channel": channel_info,
        "message_count": len(messages),
        "messages": messages,
        "entities_extracted": len(entities),
        "entities_persisted": persistence["entities_persisted"],
        "candidates_queued": persistence.get("candidates_queued", 0),
        "raw_id": persistence["raw_id"],
        "cases_created": cases["cases_created"],
        "high_risk_cases": cases["high_risk"],
        "influencer_links": cases["influencer_links"],
        "cases": cases["cases"],
    }

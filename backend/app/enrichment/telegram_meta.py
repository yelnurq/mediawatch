"""Telegram channel metadata enrichment via Telethon.

Gated on the presence of the ``telethon`` package *and* API credentials
(``TELEGRAM_API_ID`` / ``TELEGRAM_API_HASH``) plus a session string
(``TELEGRAM_SESSION``). Without any of those the function records the provider
as disabled and returns ``{"status": "unavailable", ...}`` — it never fabricates
subscriber counts or channel data.

Telethon is an async library; we drive it through a short-lived event loop so
the caller (sync FastAPI route / Celery task) sees a plain dict.
"""
from __future__ import annotations

import logging
import re

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.enrichment.telegram")

_PROVIDER = "enrich-telegram"

_USERNAME_RE = re.compile(r"[A-Za-z0-9_]{4,32}$")


def _timeout() -> float:
    try:
        return float(env("ENRICH_TIMEOUT", "12"))
    except ValueError:
        return 12.0


def normalize_username(value: str) -> str:
    """Extract a bare @username from a t.me link, @handle or raw username."""
    v = (value or "").strip()
    if not v:
        return ""
    v = re.sub(r"^https?://", "", v, flags=re.IGNORECASE)
    v = re.sub(r"^(t\.me|telegram\.me|telegram\.dog)/", "", v, flags=re.IGNORECASE)
    v = v.lstrip("@").strip("/")
    v = v.split("/")[0].split("?")[0]
    return v


def _credentials() -> tuple[int | None, str, str]:
    api_id_raw = env("TELEGRAM_API_ID")
    api_hash = env("TELEGRAM_API_HASH")
    session = env("TELEGRAM_SESSION")
    api_id: int | None = None
    if api_id_raw:
        try:
            api_id = int(api_id_raw)
        except ValueError:
            api_id = None
    return api_id, api_hash, session


def enrich_channel(value: str) -> dict:
    username = normalize_username(value)
    if not username or not _USERNAME_RE.match(username):
        record(_PROVIDER, "fallback", "invalid username")
        return {"status": "unavailable", "reason": "invalid telegram username",
                "kind": "telegram", "username": username}

    if not has_module("telethon"):
        record(_PROVIDER, "disabled", "telethon not installed")
        return {"status": "unavailable", "reason": "telethon not installed",
                "kind": "telegram", "username": username}

    api_id, api_hash, session = _credentials()
    if not api_id or not api_hash or not session:
        record(_PROVIDER, "disabled", "telegram credentials/session missing")
        return {"status": "unavailable",
                "reason": "TELEGRAM_API_ID / TELEGRAM_API_HASH / TELEGRAM_SESSION missing",
                "kind": "telegram", "username": username}

    try:
        import asyncio

        return asyncio.run(_fetch(username, api_id, api_hash, session))
    except Exception as exc:  # noqa: BLE001 - never crash on telethon errors
        logger.info("telegram enrichment failed for %s: %s", username, exc)
        return {"status": "unavailable", "reason": f"telethon error: {exc}",
                "kind": "telegram", "username": username}


async def _fetch(username: str, api_id: int, api_hash: str, session: str) -> dict:
    from telethon import TelegramClient, functions  # type: ignore
    from telethon.sessions import StringSession  # type: ignore

    client = TelegramClient(StringSession(session), api_id, api_hash, timeout=_timeout())
    try:
        await client.connect()
        if not await client.is_user_authorized():
            return {"status": "unavailable", "reason": "telegram session not authorized",
                    "kind": "telegram", "username": username}

        entity = await client.get_entity(username)
        full = await client(functions.channels.GetFullChannelRequest(channel=entity))
        return parse_full_channel(username, entity, full)
    finally:
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001
            pass


def parse_full_channel(username: str, entity, full) -> dict:
    """Map Telethon channel + full-channel objects into a flat dict.

    Kept separate (pure) so it can be unit-tested with simple stub objects.
    """
    fc = getattr(full, "full_chat", None) or full
    created = getattr(entity, "date", None)
    return {
        "status": "ok",
        "kind": "telegram",
        "username": username,
        "channel_id": getattr(entity, "id", None),
        "title": getattr(entity, "title", None),
        "verified": bool(getattr(entity, "verified", False)),
        "scam": bool(getattr(entity, "scam", False)),
        "fake": bool(getattr(entity, "fake", False)),
        "restricted": bool(getattr(entity, "restricted", False)),
        "subscribers": getattr(fc, "participants_count", None),
        "about": getattr(fc, "about", None),
        "linked_chat_id": getattr(fc, "linked_chat_id", None),
        "created": created.isoformat() if hasattr(created, "isoformat") else None,
    }

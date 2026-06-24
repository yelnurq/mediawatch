"""Real entity enrichment package.

Provides production-grade enrichment for the entity types tracked by the
platform — domains/websites, crypto wallets and Telegram channels — using real
network sources (WHOIS, RDAP, DNS, SSL, blockchain explorers, Telethon).

Every external call has a timeout and is wrapped in ``try/except`` so a missing
dependency, a missing API key or a network failure yields a structured
``{"status": "unavailable", ...}`` result rather than crashing the app or
fabricating data. Heavy/optional dependencies are imported lazily inside the
functions; nothing here imports a heavy dependency at module load time.

Public surface:
    enrich_entity(entity_type, value) -> dict
"""
from __future__ import annotations

import logging

logger = logging.getLogger("amw.enrichment")

# Default per-call network timeout (seconds). Overridable via ENRICH_TIMEOUT.
DEFAULT_TIMEOUT = 12.0


def enrich_entity(entity_type: str, value: str) -> dict:
    """Dispatch enrichment for a single entity by its type.

    Returns a plain dict that always contains a ``status`` key. On any
    unsupported type or empty value, returns an ``unavailable`` result. Never
    raises and never fabricates data.
    """
    etype = (entity_type or "").strip().lower()
    val = (value or "").strip()
    if not val:
        return {"status": "unavailable", "reason": "empty value", "kind": etype}

    try:
        if etype in ("website", "domain"):
            from app.enrichment import domains

            return domains.enrich_domain(val)
        if etype in ("wallet", "crypto", "address"):
            from app.enrichment import crypto

            return crypto.enrich_wallet(val)
        if etype == "telegram":
            from app.enrichment import telegram_meta

            return telegram_meta.enrich_channel(val)
    except Exception as exc:  # noqa: BLE001 - never crash on enrichment
        logger.warning("enrich_entity(%s,%s) failed: %s", etype, val, exc)
        return {"status": "unavailable", "reason": f"error: {exc}", "kind": etype}

    return {"status": "unavailable", "reason": f"unsupported type: {etype}", "kind": etype}

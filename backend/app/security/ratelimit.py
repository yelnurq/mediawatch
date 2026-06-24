"""Rate limiting via slowapi (optional).

Exposes a module-level :data:`limiter` plus helpers to wire it into FastAPI.
``slowapi`` is an optional base dependency: when it is absent every helper
degrades to a no-op and the capability is recorded as ``disabled`` so the app
still boots and serves traffic unthrottled.

The limiter is keyed on the remote address and (when ``REDIS_URL`` is set) uses
Redis for shared storage across workers; otherwise it falls back to in-memory
storage automatically.
"""
from __future__ import annotations

import logging

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.security.ratelimit")

# Default limit applied by decorated routes; operators can tune per-route.
DEFAULT_LIMIT = "120/minute"
AUTH_LIMIT = "20/minute"  # tighter limit for login / register


def _build_limiter():
    """Construct a slowapi Limiter, or ``None`` if slowapi is unavailable."""
    if not has_module("slowapi"):
        record("security.ratelimit", "disabled", "slowapi missing")
        return None
    try:
        from slowapi import Limiter
        from slowapi.util import get_remote_address

        storage_uri = env("REDIS_URL", "") or None
        kwargs = {"key_func": get_remote_address, "default_limits": [DEFAULT_LIMIT]}
        if storage_uri:
            kwargs["storage_uri"] = storage_uri
        limiter = Limiter(**kwargs)
        record(
            "security.ratelimit",
            "real",
            f"slowapi storage={'redis' if storage_uri else 'memory'}",
        )
        return limiter
    except Exception as exc:  # noqa: BLE001 - never crash at import
        logger.warning("slowapi limiter init failed: %s", exc)
        record("security.ratelimit", "disabled", f"init error: {exc}")
        return None


# Built once at import; ``None`` means rate limiting is unavailable / disabled.
limiter = _build_limiter()


def register_rate_limiting(app) -> bool:
    """Attach the limiter + 429 handler + middleware to a FastAPI app.

    Returns True when slowapi was wired in, False (no-op) otherwise. Safe to
    call unconditionally from ``app.main``.
    """
    if limiter is None:
        return False
    try:
        from slowapi import _rate_limit_exceeded_handler
        from slowapi.errors import RateLimitExceeded
        from slowapi.middleware import SlowAPIMiddleware

        app.state.limiter = limiter
        app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
        app.add_middleware(SlowAPIMiddleware)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("register_rate_limiting failed: %s", exc)
        return False

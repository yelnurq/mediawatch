"""Opt-in security layer (auth, RBAC, audit, PII masking, rate limiting).

Everything here is *additive* and *opt-in*. The whole layer is gated by the
``AUTH_ENABLED`` environment flag, which defaults to ``false`` so the existing
frontend keeps working with zero changes. When auth is disabled:

* ``get_current_user`` / ``require_role`` return a synthetic admin principal,
  so any endpoint that depends on them keeps serving traffic.
* The audit middleware still records mutating requests (best-effort).
* Rate limiting is a no-op unless ``slowapi`` is installed.

Heavy / optional dependencies (``python-jose``, ``passlib``, ``slowapi``) are
imported lazily inside functions and wrapped in ``try/except ImportError`` so
the base image always boots even when they are absent. Capability state is
reported through :mod:`app.capabilities`.
"""
from __future__ import annotations

from app.capabilities import env_flag


def auth_enabled() -> bool:
    """True when the operator has explicitly turned auth on."""
    return env_flag("AUTH_ENABLED", False)

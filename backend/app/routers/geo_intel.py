"""Real geo-intelligence API.

POST /geo/resolve  {"type": "phone"|"ip"|"domain", "value": "..."}

Resolves an identifier to an approximate geographic location using the real
``app.providers.geo`` provider (offline phone geocoding, MaxMind GeoIP, DNS).
Never returns 500: unavailable capabilities surface as
``{"status": "disabled"|"fallback", "reason": ...}`` with HTTP 200.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter
from pydantic import BaseModel, Field

logger = logging.getLogger("amw.routers.geo_intel")

router = APIRouter(tags=["geo-intel"])

_ALLOWED = {"phone", "ip", "domain"}


class ResolveRequest(BaseModel):
    type: str = Field(..., description="One of phone | ip | domain")
    value: str = Field(..., description="The identifier to geolocate")


@router.post("/geo/resolve")
def resolve(req: ResolveRequest):
    kind = (req.type or "").strip().lower()
    value = (req.value or "").strip()

    if kind not in _ALLOWED:
        return {
            "status": "disabled",
            "reason": f"unsupported type {req.type!r}; expected one of {sorted(_ALLOWED)}",
            "type": req.type,
        }
    if not value:
        return {"status": "disabled", "reason": "empty value", "type": kind}

    try:
        from app.providers import geo as geo_provider

        result = geo_provider.resolve(kind, value)
    except Exception as exc:  # noqa: BLE001 - never 500
        logger.warning("geo resolve failed for %s=%r: %s", kind, value, exc)
        return {"status": "disabled", "reason": f"error: {exc}", "type": kind, "value": value}

    return {"type": kind, "value": value, "result": result}


@router.get("/geo/capability")
def capability():
    """Report whether the geo provider is running real backends."""
    try:
        from app.providers import geo as geo_provider

        return {"status": "ok", "mode": geo_provider.mode()}
    except Exception as exc:  # noqa: BLE001
        return {"status": "disabled", "reason": str(exc)}

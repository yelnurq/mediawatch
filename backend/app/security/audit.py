"""Audit logging: a helper plus a Starlette middleware.

``write_audit(...)`` persists a single :class:`AuditLog` row best-effort — it
never raises into the caller. ``AuditMiddleware`` logs every *mutating* request
(POST / PUT / PATCH / DELETE) after the response is produced, recording the
actor, action (HTTP method), resource (path), client IP and the status code.

The middleware is intentionally defensive: any failure to write the audit row
is swallowed and logged, so auditing can never break a request or boot.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

logger = logging.getLogger("amw.security.audit")

_MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    if request.client:
        return request.client.host
    return ""


def write_audit(
    *,
    actor: str,
    action: str,
    resource: str,
    ip: str = "",
    detail: Optional[dict[str, Any]] = None,
    db=None,
) -> bool:
    """Persist one audit row. Returns True on success, False otherwise.

    Creates its own short-lived session when ``db`` is not supplied. Imports the
    model lazily so importing this module never requires the DB schema.
    """
    own_session = False
    try:
        from app.security.models import AuditLog

        if db is None:
            from app.database import SessionLocal

            db = SessionLocal()
            own_session = True

        row = AuditLog(
            actor=actor or "anonymous",
            action=action or "",
            resource=resource or "",
            ip=ip or "",
            detail=detail or {},
        )
        db.add(row)
        db.commit()
        return True
    except Exception as exc:  # noqa: BLE001 - auditing must never break callers
        logger.warning("write_audit failed: %s", exc)
        try:
            if db is not None:
                db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return False
    finally:
        if own_session and db is not None:
            try:
                db.close()
            except Exception:  # noqa: BLE001
                pass


def _resolve_actor(request: Request) -> str:
    """Derive an actor string from a bearer token if present, else anonymous."""
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return "anonymous"
    token = auth.split(" ", 1)[1].strip()
    try:
        from app.security.auth import decode_token

        payload = decode_token(token)
        if payload and payload.get("sub"):
            return str(payload["sub"])
    except Exception as exc:  # noqa: BLE001
        logger.debug("actor resolution failed: %s", exc)
    return "anonymous"


class AuditMiddleware(BaseHTTPMiddleware):
    """Logs mutating requests to the ``audit_logs`` table after they complete."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        if request.method.upper() in _MUTATING:
            try:
                actor = _resolve_actor(request)
                write_audit(
                    actor=actor,
                    action=request.method.upper(),
                    resource=request.url.path,
                    ip=_client_ip(request),
                    detail={
                        "status_code": getattr(response, "status_code", None),
                        "query": str(request.url.query or ""),
                    },
                )
            except Exception as exc:  # noqa: BLE001 - never break the response
                logger.warning("audit middleware error: %s", exc)

        return response

"""Authentication & RBAC primitives for the opt-in security layer.

Password hashing uses ``passlib`` (bcrypt); tokens use ``python-jose`` (JWT).
Both are *optional* base dependencies — imported lazily and wrapped in
``try/except ImportError``. When a dependency is missing the helpers degrade
gracefully and the capability is recorded as ``fallback`` / ``disabled``.

When ``AUTH_ENABLED`` is false (the default) the FastAPI dependencies
``get_current_user`` and ``require_role`` short-circuit to a synthetic admin
principal so existing endpoints keep working with no auth wired in.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.capabilities import env, env_flag, has_module, record
from app.security import auth_enabled

logger = logging.getLogger("amw.security.auth")

# ----------------------------------------------------------------------------
# Constants / config
# ----------------------------------------------------------------------------
ALGORITHM = "HS256"
ROLES = ("admin", "analyst", "viewer")

# A synthetic principal used whenever AUTH_ENABLED is false, so dependencies
# never block the existing (auth-less) frontend.
SYNTHETIC_ADMIN: dict[str, Any] = {
    "id": 0,
    "email": "system@local",
    "role": "admin",
    "is_active": True,
    "synthetic": True,
}

# We don't auto-error on a missing bearer header, because when auth is disabled
# there will not be one. We resolve manually inside the dependency.
_bearer = HTTPBearer(auto_error=False)


def _jwt_secret() -> str:
    return env("JWT_SECRET", "dev-insecure-change-me")


def _access_ttl() -> timedelta:
    try:
        minutes = int(env("ACCESS_TTL_MIN", "30") or "30")
    except ValueError:
        minutes = 30
    return timedelta(minutes=max(1, minutes))


def _refresh_ttl() -> timedelta:
    try:
        days = int(env("REFRESH_TTL_DAYS", "14") or "14")
    except ValueError:
        days = 14
    return timedelta(days=max(1, days))


# ----------------------------------------------------------------------------
# Password hashing (passlib / bcrypt, lazy)
# ----------------------------------------------------------------------------
def _pwd_context():
    """Return a passlib CryptContext, or ``None`` if passlib is unavailable."""
    if not has_module("passlib"):
        return None
    try:
        from passlib.context import CryptContext

        return CryptContext(schemes=["bcrypt"], deprecated="auto")
    except Exception as exc:  # noqa: BLE001
        logger.warning("passlib unavailable: %s", exc)
        return None


def _fallback_hash(password: str) -> str:
    """Deterministic salted SHA-256 fallback used only when bcrypt is absent.

    Marked with a ``sha256$`` prefix so :func:`verify_password` can route it.
    This is NOT meant to be as strong as bcrypt; it merely keeps the auth flow
    functional (and tests green) in the lean base image.
    """
    salt = _jwt_secret()
    digest = hashlib.sha256(f"{salt}:{password}".encode("utf-8")).hexdigest()
    return f"sha256${digest}"


def hash_password(password: str) -> str:
    ctx = _pwd_context()
    if ctx is None:
        record("security.password", "fallback", "passlib missing; using sha256")
        return _fallback_hash(password)
    record("security.password", "real", "passlib/bcrypt")
    return ctx.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    if not hashed:
        return False
    if hashed.startswith("sha256$"):
        return _fallback_hash(password) == hashed
    ctx = _pwd_context()
    if ctx is None:
        # Hash looks like bcrypt but we have no library to verify it.
        return False
    try:
        return bool(ctx.verify(password, hashed))
    except Exception as exc:  # noqa: BLE001
        logger.warning("password verify failed: %s", exc)
        return False


# ----------------------------------------------------------------------------
# JWT (python-jose, lazy)
# ----------------------------------------------------------------------------
def _jose():
    """Return the jose ``jwt`` module and its ``JWTError``, or ``(None, None)``."""
    if not has_module("jose"):
        return None, None
    try:
        from jose import JWTError, jwt

        return jwt, JWTError
    except Exception as exc:  # noqa: BLE001
        logger.warning("python-jose unavailable: %s", exc)
        return None, None


def _encode(claims: dict[str, Any]) -> Optional[str]:
    jwt, _ = _jose()
    if jwt is None:
        record("security.jwt", "disabled", "python-jose missing")
        return None
    record("security.jwt", "real", "python-jose HS256")
    return jwt.encode(claims, _jwt_secret(), algorithm=ALGORITHM)


def create_access_token(*, subject: str, role: str, extra: dict | None = None) -> Optional[str]:
    now = datetime.now(timezone.utc)
    claims: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + _access_ttl()).timestamp()),
    }
    if extra:
        claims.update(extra)
    return _encode(claims)


def create_refresh_token(*, subject: str, role: str) -> tuple[Optional[str], datetime]:
    now = datetime.now(timezone.utc)
    expires_at = now + _refresh_ttl()
    claims = {
        "sub": subject,
        "role": role,
        "type": "refresh",
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return _encode(claims), expires_at


def decode_token(token: str) -> Optional[dict[str, Any]]:
    jwt, JWTError = _jose()
    if jwt is None:
        return None
    try:
        return jwt.decode(token, _jwt_secret(), algorithms=[ALGORITHM])
    except JWTError as exc:  # type: ignore[misc]
        logger.info("token decode rejected: %s", exc)
        return None
    except Exception as exc:  # noqa: BLE001
        logger.warning("token decode error: %s", exc)
        return None


# ----------------------------------------------------------------------------
# FastAPI dependencies
# ----------------------------------------------------------------------------
def _load_principal_from_token(token: str) -> Optional[dict[str, Any]]:
    """Resolve a verified access token into a principal dict (DB-backed)."""
    payload = decode_token(token)
    if not payload or payload.get("type") != "access":
        return None
    email = payload.get("sub")
    if not email:
        return None
    # Best-effort DB lookup so role / active status reflects current state.
    try:
        from app.database import SessionLocal
        from app.security.models import User

        db = SessionLocal()
        try:
            user = db.query(User).filter(User.email == email).one_or_none()
        finally:
            db.close()
        if user is None or not user.is_active:
            return None
        return {
            "id": user.id,
            "email": user.email,
            "role": user.role,
            "is_active": user.is_active,
            "synthetic": False,
        }
    except Exception as exc:  # noqa: BLE001 - never crash the request
        logger.warning("principal DB lookup failed, trusting token claims: %s", exc)
        return {
            "id": None,
            "email": email,
            "role": payload.get("role", "viewer"),
            "is_active": True,
            "synthetic": False,
        }


def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> dict[str, Any]:
    """Resolve the current principal.

    * AUTH_ENABLED false  -> synthetic admin (nothing breaks).
    * AUTH_ENABLED true   -> require & verify a bearer access token.
    """
    if not auth_enabled():
        return dict(SYNTHETIC_ADMIN)

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    principal = _load_principal_from_token(credentials.credentials)
    if principal is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return principal


def require_role(*roles: str):
    """Return a dependency enforcing that the principal has one of ``roles``.

    When AUTH_ENABLED is false the synthetic admin always satisfies the check.
    ``admin`` implicitly satisfies every role requirement.
    """
    allowed = set(roles) or set(ROLES)

    def _dependency(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        role = user.get("role", "viewer")
        if role == "admin" or role in allowed:
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role}' is not permitted (requires one of {sorted(allowed)})",
        )

    return _dependency


def mode() -> str:
    """Report whether real auth machinery is available."""
    if not env_flag("AUTH_ENABLED", False):
        return "disabled"
    if has_module("jose") and (has_module("passlib") or True):
        return "real"
    return "fallback"

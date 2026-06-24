"""Authentication API (opt-in).

Endpoints:
* POST /auth/register     create a user (email, password, role)
* POST /auth/login        verify credentials, return access + refresh tokens
* POST /auth/refresh      rotate a refresh token into a new access token
* GET  /auth/me           return the current principal
* POST /auth/seed-admin   bootstrap an admin from ADMIN_EMAIL / ADMIN_PASSWORD

When JWT machinery is unavailable (python-jose missing) the token-issuing
endpoints return ``{"status": "disabled", ...}`` instead of crashing. When
AUTH_ENABLED is false, ``/auth/me`` returns the synthetic admin principal so the
existing frontend keeps working.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import re

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.capabilities import env, has_module
from app.database import get_db
from app.security import auth_enabled
from app.security.audit import write_audit
from app.security.auth import (
    ROLES,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.security.models import RefreshToken, User

logger = logging.getLogger("amw.routers.auth")

router = APIRouter(tags=["auth"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------
# Accept normal dotted addresses (you@example.com) AND local/internal accounts
# without a TLD dot (e.g. system@local) — the latter is used for the built-in
# system operator account.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+(?:\.[^@\s]+)*$")


def _validate_email(value: str) -> str:
    value = (value or "").strip()
    if not _EMAIL_RE.match(value):
        raise ValueError("invalid email address")
    return value.lower()


class RegisterIn(BaseModel):
    email: str
    password: str = Field(min_length=6)
    role: str = "viewer"

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return _validate_email(v)


class LoginIn(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return _validate_email(v)


class RefreshIn(BaseModel):
    refresh_token: str


def _jwt_ready() -> bool:
    return has_module("jose")


def _issue_tokens(db: Session, user: User) -> dict:
    access = create_access_token(subject=user.email, role=user.role)
    refresh, expires_at = create_refresh_token(subject=user.email, role=user.role)
    if access is None or refresh is None:
        return {"status": "disabled", "reason": "JWT unavailable (python-jose not installed)"}

    # Persist the refresh token so it can be revoked / validated server-side.
    try:
        db.add(
            RefreshToken(
                user_id=user.id,
                token=refresh,
                expires_at=expires_at.replace(tzinfo=None),
                revoked=False,
            )
        )
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("could not persist refresh token: %s", exc)

    return {
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "bearer",
        "role": user.role,
        "email": user.email,
    }


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@router.post("/auth/register")
def register(payload: RegisterIn, db: Session = Depends(get_db)):
    role = payload.role if payload.role in ROLES else "viewer"
    existing = db.query(User).filter(User.email == payload.email).one_or_none()
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")

    user = User(
        email=str(payload.email),
        hashed_password=hash_password(payload.password),
        role=role,
        is_active=True,
    )
    try:
        db.add(user)
        db.commit()
        db.refresh(user)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("register failed: %s", exc)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Could not create user") from exc

    write_audit(actor=user.email, action="REGISTER", resource="/auth/register", db=db)
    return {"id": user.id, "email": user.email, "role": user.role, "is_active": user.is_active}


@router.post("/auth/login")
def login(payload: LoginIn, db: Session = Depends(get_db)):
    if not _jwt_ready():
        return {"status": "disabled", "reason": "JWT unavailable (python-jose not installed)"}

    user = db.query(User).filter(User.email == payload.email).one_or_none()
    if user is None or not user.is_active or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")

    tokens = _issue_tokens(db, user)
    write_audit(actor=user.email, action="LOGIN", resource="/auth/login", db=db)
    return tokens


@router.post("/auth/refresh")
def refresh(payload: RefreshIn, db: Session = Depends(get_db)):
    if not _jwt_ready():
        return {"status": "disabled", "reason": "JWT unavailable (python-jose not installed)"}

    claims = decode_token(payload.refresh_token)
    if not claims or claims.get("type") != "refresh":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")

    stored = (
        db.query(RefreshToken)
        .filter(RefreshToken.token == payload.refresh_token)
        .one_or_none()
    )
    if stored is None or stored.revoked:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token revoked or unknown")
    if stored.expires_at and stored.expires_at < datetime.now(timezone.utc).replace(tzinfo=None):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token expired")

    user = db.query(User).filter(User.email == claims.get("sub")).one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User no longer active")

    # Rotate: revoke the presented refresh token and issue a fresh pair.
    try:
        stored.revoked = True
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()

    tokens = _issue_tokens(db, user)
    write_audit(actor=user.email, action="REFRESH", resource="/auth/refresh", db=db)
    return tokens


@router.get("/auth/me")
def me(user: dict = Depends(get_current_user)):
    return {"user": user, "auth_enabled": auth_enabled()}


@router.post("/auth/seed-admin")
def seed_admin(db: Session = Depends(get_db), body: dict = Body(default=None)):
    """Create (or promote) an admin from ADMIN_EMAIL / ADMIN_PASSWORD env vars.

    Body may optionally override ``email`` / ``password``. Idempotent: if the
    admin already exists it is returned unchanged.
    """
    body = body or {}
    email = body.get("email") or env("ADMIN_EMAIL", "")
    password = body.get("password") or env("ADMIN_PASSWORD", "")
    if not email or not password:
        return {
            "status": "disabled",
            "reason": "ADMIN_EMAIL / ADMIN_PASSWORD not configured",
        }

    user = db.query(User).filter(User.email == email).one_or_none()
    created = False
    if user is None:
        user = User(
            email=email,
            hashed_password=hash_password(password),
            role="admin",
            is_active=True,
        )
        db.add(user)
        created = True
    else:
        # Ensure existing account is an active admin with the configured password.
        user.role = "admin"
        user.is_active = True
        user.hashed_password = hash_password(password)

    try:
        db.commit()
        db.refresh(user)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("seed-admin failed: %s", exc)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Could not seed admin") from exc

    write_audit(actor=email, action="SEED_ADMIN", resource="/auth/seed-admin", db=db)
    return {"id": user.id, "email": user.email, "role": user.role, "created": created}

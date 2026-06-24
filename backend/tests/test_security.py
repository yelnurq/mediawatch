"""Tests for the opt-in security layer.

All tests pass WITHOUT AUTH_ENABLED set and without the optional deps being
installed (they assert graceful fallback). The real branches are exercised by
monkeypatching the environment / forcing AUTH_ENABLED on.

DB-backed tests use an in-memory SQLite engine bound to the security models so
they never touch the production Postgres schema.
"""
from __future__ import annotations

import importlib

import pytest

from app.capabilities import has_module
from app.security import auth as auth_mod
from app.security.pii import mask_pii


# ---------------------------------------------------------------------------
# PII masking — pure, no deps
# ---------------------------------------------------------------------------
def test_mask_email():
    out = mask_pii("contact me at john.doe@example.com please")
    assert "john.doe@example.com" not in out
    assert "@example.com" in out
    assert out.startswith("contact me at j***@example.com")


def test_mask_phone():
    out = mask_pii("call +7 701 234 5678 now")
    assert "701 234 5678" not in out
    assert out.endswith("now")
    assert "5678" in out  # last 4 retained


def test_mask_card_luhn():
    # 4111 1111 1111 1111 is a valid test Visa (passes Luhn)
    out = mask_pii("card 4111 1111 1111 1111")
    assert "4111 1111 1111 1111" not in out
    assert out.endswith("1111")
    assert "****" in out


def test_mask_non_card_digits_preserved():
    # A short ID should not be treated as a card.
    out = mask_pii("order 12345")
    assert "12345" in out


def test_mask_eth_wallet():
    addr = "0x52908400098527886E0F7030069857D2E4169EE7"
    out = mask_pii(f"send to {addr}")
    assert addr not in out
    assert out.startswith("send to 0x52")


# ---------------------------------------------------------------------------
# Password hashing (works with or without passlib via sha256 fallback)
# ---------------------------------------------------------------------------
def test_password_roundtrip():
    h = auth_mod.hash_password("s3cret!")
    assert h and h != "s3cret!"
    assert auth_mod.verify_password("s3cret!", h) is True
    assert auth_mod.verify_password("wrong", h) is False


def test_password_fallback_when_passlib_missing(monkeypatch):
    monkeypatch.setattr(auth_mod, "_pwd_context", lambda: None)
    h = auth_mod.hash_password("hunter2")
    assert h.startswith("sha256$")
    assert auth_mod.verify_password("hunter2", h) is True


# ---------------------------------------------------------------------------
# AUTH disabled -> synthetic admin principal
# ---------------------------------------------------------------------------
def test_get_current_user_synthetic_admin_when_disabled(monkeypatch):
    monkeypatch.delenv("AUTH_ENABLED", raising=False)

    class _Req:  # minimal stand-in for fastapi Request
        headers = {}
        client = None

    principal = auth_mod.get_current_user(_Req(), credentials=None)
    assert principal["role"] == "admin"
    assert principal["synthetic"] is True


def test_require_role_allows_when_disabled(monkeypatch):
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    dep = auth_mod.require_role("admin")
    out = dep(user=dict(auth_mod.SYNTHETIC_ADMIN))
    assert out["role"] == "admin"


def test_require_role_denies_viewer():
    dep = auth_mod.require_role("admin")
    viewer = {"id": 1, "email": "v@x", "role": "viewer", "is_active": True}
    with pytest.raises(Exception) as exc:
        dep(user=viewer)
    # HTTPException carries a 403 status code
    assert getattr(exc.value, "status_code", None) == 403


def test_require_role_admin_satisfies_any():
    dep = auth_mod.require_role("analyst")
    admin = {"id": 1, "email": "a@x", "role": "admin", "is_active": True}
    assert dep(user=admin)["role"] == "admin"


# ---------------------------------------------------------------------------
# JWT roundtrip — only meaningful when python-jose is installed
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not has_module("jose"), reason="python-jose not installed")
def test_jwt_roundtrip(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret")
    tok = auth_mod.create_access_token(subject="u@x", role="analyst")
    assert tok
    claims = auth_mod.decode_token(tok)
    assert claims["sub"] == "u@x"
    assert claims["role"] == "analyst"
    assert claims["type"] == "access"


def test_jwt_disabled_returns_none(monkeypatch):
    # Force the jose loader to report missing.
    monkeypatch.setattr(auth_mod, "_jose", lambda: (None, None))
    assert auth_mod.create_access_token(subject="u@x", role="viewer") is None
    assert auth_mod.decode_token("anything") is None


# ---------------------------------------------------------------------------
# Register + login JWT roundtrip against an in-memory DB
# ---------------------------------------------------------------------------
@pytest.fixture()
def sqlite_db(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base
    import app.security.models as sec_models  # noqa: F401 - registers tables

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(
        bind=engine,
        tables=[
            sec_models.User.__table__,
            sec_models.AuditLog.__table__,
            sec_models.RefreshToken.__table__,
        ],
    )
    db = TestSession()
    try:
        yield db
    finally:
        db.close()


@pytest.mark.skipif(not has_module("jose"), reason="python-jose not installed")
def test_register_and_login_flow(sqlite_db, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret")
    from app.routers import auth as auth_router

    reg = auth_router.register(
        auth_router.RegisterIn(email="alice@example.com", password="passw0rd", role="analyst"),
        db=sqlite_db,
    )
    assert reg["email"] == "alice@example.com"
    assert reg["role"] == "analyst"

    tokens = auth_router.login(
        auth_router.LoginIn(email="alice@example.com", password="passw0rd"),
        db=sqlite_db,
    )
    assert tokens.get("token_type") == "bearer"
    assert tokens.get("access_token")
    assert tokens.get("refresh_token")

    # Verify the issued access token decodes to the right subject/role.
    claims = auth_mod.decode_token(tokens["access_token"])
    assert claims["sub"] == "alice@example.com"
    assert claims["role"] == "analyst"


def test_login_disabled_without_jose(sqlite_db, monkeypatch):
    from app.routers import auth as auth_router

    monkeypatch.setattr(auth_router, "_jwt_ready", lambda: False)
    out = auth_router.login(
        auth_router.LoginIn(email="x@example.com", password="whatever"),
        db=sqlite_db,
    )
    assert out["status"] == "disabled"


def test_seed_admin_requires_config(sqlite_db, monkeypatch):
    from app.routers import auth as auth_router

    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    out = auth_router.seed_admin(db=sqlite_db, body=None)
    assert out["status"] == "disabled"


def test_seed_admin_creates(sqlite_db, monkeypatch):
    from app.routers import auth as auth_router

    monkeypatch.setenv("ADMIN_EMAIL", "root@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "rootpass1")
    out = auth_router.seed_admin(db=sqlite_db, body=None)
    assert out["email"] == "root@example.com"
    assert out["role"] == "admin"
    assert out["created"] is True


# ---------------------------------------------------------------------------
# Audit helper is best-effort and never raises
# ---------------------------------------------------------------------------
def test_write_audit_best_effort(sqlite_db):
    from app.security.audit import write_audit

    ok = write_audit(
        actor="tester",
        action="POST",
        resource="/x",
        ip="1.2.3.4",
        detail={"k": "v"},
        db=sqlite_db,
    )
    assert ok is True


def test_ratelimit_module_imports():
    # Importing must never raise even when slowapi is absent.
    mod = importlib.import_module("app.security.ratelimit")
    # limiter is either a Limiter or None; register is a no-op when None.
    assert hasattr(mod, "limiter")
    assert callable(mod.register_rate_limiting)

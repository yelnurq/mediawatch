"""Tiny runtime key/value settings (DB-backed) for togglable behaviour."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AppSetting


def get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.get(AppSetting, key)
    return row.value if row else default


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(AppSetting, key)
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))
    db.commit()


def get_bool(db: Session, key: str, default: bool) -> bool:
    raw = get_setting(db, key, "")
    if raw == "":
        return default
    return raw.lower() in ("1", "true", "yes", "on")

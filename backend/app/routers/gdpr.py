"""GDPR / data-subject rights API (opt-in security layer).

* POST /gdpr/delete   cascading anonymization for a subject (by email or
                      entity value). Right to erasure: PII is overwritten with
                      irreversible placeholders rather than hard-deleting rows,
                      preserving referential integrity of investigations.
* GET  /gdpr/export   return a portable bundle of everything the platform
                      holds about a subject (right to data portability), with
                      PII masked in free-text fields.

Both endpoints are gated by ``require_role("admin")`` so only privileged
operators can run them. With AUTH_ENABLED false the synthetic admin satisfies
this, keeping the endpoints usable in single-tenant deployments. Endpoints
never return 500: data-layer failures degrade to a JSON error envelope.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, Comment, Entity
from app.security.audit import write_audit
from app.security.auth import require_role
from app.security.pii import mask_pii, scrub

logger = logging.getLogger("amw.routers.gdpr")

router = APIRouter(tags=["gdpr"])


class DeleteIn(BaseModel):
    subject: str  # email, username, wallet, phone — any entity value or account handle
    reason: str = "data-subject erasure request"


def _anon_token(subject: str) -> str:
    digest = hashlib.sha256(subject.lower().encode("utf-8")).hexdigest()[:12]
    return f"anon_{digest}"


@router.post("/gdpr/delete")
def gdpr_delete(
    payload: DeleteIn,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
):
    subject = (payload.subject or "").strip()
    if not subject:
        return {"status": "error", "reason": "subject is required"}

    token = _anon_token(subject)
    affected = {"entities": 0, "accounts": 0, "comments": 0, "users": 0}

    try:
        # 1) Entities matching the subject value -> anonymize value & notes.
        ents = db.query(Entity).filter(Entity.value == subject).all()
        for e in ents:
            e.value = token
            e.notes = "[redacted: GDPR erasure]"
            affected["entities"] += 1

        # 2) Accounts where username / display / bio identify the subject.
        accts = (
            db.query(Account)
            .filter((Account.username == subject) | (Account.display_name == subject))
            .all()
        )
        for a in accts:
            a.username = token
            a.display_name = token
            a.bio = "[redacted: GDPR erasure]"
            affected["accounts"] += 1

        # 3) Comments authored by the subject -> anonymize author & body PII.
        comments = db.query(Comment).filter(Comment.author == subject).all()
        for c in comments:
            c.author = token
            c.body = mask_pii(c.body or "")
            affected["comments"] += 1

        # 4) Security users with this email -> deactivate & scrub credentials.
        try:
            from app.security.models import User

            users = db.query(User).filter(User.email == subject).all()
            for u in users:
                u.email = f"{token}@redacted.invalid"
                u.hashed_password = ""
                u.is_active = False
                affected["users"] += 1
        except Exception as exc:  # noqa: BLE001
            logger.debug("user scrub skipped: %s", exc)

        db.commit()
    except Exception as exc:  # noqa: BLE001 - never 500
        db.rollback()
        logger.warning("gdpr delete failed: %s", exc)
        return {"status": "error", "reason": f"erasure failed: {exc}"}

    write_audit(
        actor=user.get("email", "admin"),
        action="GDPR_DELETE",
        resource="/gdpr/delete",
        detail={"subject_token": token, "affected": affected, "reason": payload.reason},
        db=db,
    )
    return {
        "status": "ok",
        "subject_token": token,
        "anonymized": affected,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/gdpr/export")
def gdpr_export(
    subject: str = Query(..., description="email, username, wallet or phone"),
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
):
    subject = (subject or "").strip()
    if not subject:
        return {"status": "error", "reason": "subject query param is required"}

    bundle: dict = {"subject": mask_pii(subject), "records": {}}
    try:
        ents = db.query(Entity).filter(Entity.value == subject).all()
        bundle["records"]["entities"] = [
            scrub({"id": e.id, "type": e.type, "value": e.value, "risk": e.risk, "notes": e.notes})
            for e in ents
        ]

        accts = (
            db.query(Account)
            .filter((Account.username == subject) | (Account.display_name == subject))
            .all()
        )
        bundle["records"]["accounts"] = [
            scrub(
                {
                    "id": a.id,
                    "username": a.username,
                    "display_name": a.display_name,
                    "platform": a.platform,
                    "bio": a.bio,
                    "country": a.country,
                    "city": a.city,
                }
            )
            for a in accts
        ]

        comments = db.query(Comment).filter(Comment.author == subject).all()
        bundle["records"]["comments"] = [
            {"id": c.id, "case_id": c.case_id, "body": mask_pii(c.body or "")}
            for c in comments
        ]

        try:
            from app.security.models import User

            users = db.query(User).filter(User.email == subject).all()
            bundle["records"]["users"] = [
                {"id": u.id, "email": mask_pii(u.email), "role": u.role, "is_active": u.is_active}
                for u in users
            ]
        except Exception as exc:  # noqa: BLE001
            logger.debug("user export skipped: %s", exc)
            bundle["records"]["users"] = []
    except Exception as exc:  # noqa: BLE001 - never 500
        logger.warning("gdpr export failed: %s", exc)
        return {"status": "error", "reason": f"export failed: {exc}"}

    bundle["counts"] = {k: len(v) for k, v in bundle["records"].items()}
    bundle["generated_at"] = datetime.now(timezone.utc).isoformat()

    write_audit(
        actor=user.get("email", "admin"),
        action="GDPR_EXPORT",
        resource="/gdpr/export",
        detail={"counts": bundle["counts"]},
        db=db,
    )
    return {"status": "ok", "bundle": bundle}

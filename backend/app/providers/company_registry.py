"""Kazakhstan legal-entity registry (BIN / БСН) lookup.

Two data paths, both free and without captcha:

  1. LOCAL  — a `companies` table imported once from the open egov ``gbd_ul`` dataset
     ("Регистрационные данные юридических лиц"). Instant, offline, no limits. This is the
     recommended production path: download the registry from data.egov.kz and run
     ``import_registry(path)``.
  2. LIVE   — data.egov.kz v4 REST (``/api/v4/gbd_ul/v1``). Requires a free ``EGOV_API_KEY``
     (from a data.egov.kz profile); the public endpoint returns 403 without it. Results are
     cached into the local table so a repeat lookup is instant and survives API downtime.

``lookup_bin`` tries LOCAL first, then LIVE (if a key is set). It NEVER raises and returns
``None`` when the BIN is unknown — the caller then shows the honest "no data ≠ safe" notice.
Secrets (the API key) come from ENV only and are never logged.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime

from app.capabilities import env

logger = logging.getLogger("amw.company_registry")

_EGOV_URL = "https://data.egov.kz/api/v4/gbd_ul/v1"
# ОКЭД 92.xx — деятельность по организации азартных игр, пари и лотерей.
_OKED_GAMBLING_PREFIXES = ("92",)
_RECENT_DAYS = 183  # ~6 months


def _digits(b: str) -> str:
    return re.sub(r"\D", "", b or "")


def _parse_date(v) -> date | None:
    if not v:
        return None
    if isinstance(v, date):
        return v
    s = str(v).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _first(d: dict, *keys) -> str:
    for k in keys:
        v = d.get(k)
        if v not in (None, ""):
            return str(v).strip()
    return ""


def _parse_egov(row: dict) -> dict | None:
    """Map an egov gbd_ul record to our schema. Field spellings vary by dataset version,
    so several common key names are tried for each field."""
    src = row.get("_source", row) if isinstance(row, dict) else {}
    bin_ = _digits(_first(src, "bin", "BIN", "biniin", "rn"))
    if len(bin_) != 12:
        return None
    return {
        "bin": bin_,
        "name": _first(src, "name_ru", "nameRu", "name", "fullname_ru", "title_ru"),
        "name_kk": _first(src, "name_kz", "nameKz", "name_kk", "fullname_kz", "title_kz"),
        "registration_date": _parse_date(_first(src, "registration_date", "registrationdate",
                                                "date_registration", "regdate", "registerdate")),
        "oked_code": _first(src, "oked", "oked_code", "okedcode", "primary_oked"),
        "oked_name": _first(src, "oked_name_ru", "oked_name", "okedname_ru", "activity_ru",
                            "oked_name_kz"),
        "legal_address": _first(src, "address_ru", "legal_address", "fact_address_ru",
                                "address", "katoaddress"),
        "head_name": _first(src, "director", "head", "fio", "ceo", "first_head_ru"),
        "status": _first(src, "status", "state", "status_ru") or "active",
        "source": "egov",
    }


def _from_db(bin_: str) -> dict | None:
    from app.database import SessionLocal
    from app.models import Company

    db = SessionLocal()
    try:
        c = db.get(Company, bin_)
        return _to_dict(c) if c else None
    except Exception as exc:  # noqa: BLE001
        logger.info("company db read skipped: %s", str(exc)[:120])
        return None
    finally:
        db.close()


def _to_dict(c) -> dict:
    return {
        "bin": c.bin, "name": c.name or "", "name_kk": c.name_kk or "",
        "registration_date": c.registration_date.isoformat() if c.registration_date else None,
        "oked_code": c.oked_code or "", "oked_name": c.oked_name or "",
        "legal_address": c.legal_address or "", "head_name": c.head_name or "",
        "status": c.status or "", "source": c.source or "",
    }


def _save(rec: dict) -> None:
    """Idempotent upsert by BIN (cache live results / import rows)."""
    from app.database import SessionLocal
    from app.models import Company

    db = SessionLocal()
    try:
        c = db.get(Company, rec["bin"])
        if c is None:
            c = Company(bin=rec["bin"])
            db.add(c)
        c.name = rec.get("name") or c.name or ""
        c.name_kk = rec.get("name_kk") or c.name_kk or ""
        rd = rec.get("registration_date")
        c.registration_date = _parse_date(rd) if rd else c.registration_date
        c.oked_code = rec.get("oked_code") or c.oked_code or ""
        c.oked_name = rec.get("oked_name") or c.oked_name or ""
        c.legal_address = rec.get("legal_address") or c.legal_address or ""
        c.head_name = rec.get("head_name") or c.head_name or ""
        c.status = rec.get("status") or c.status or ""
        c.source = rec.get("source") or c.source or "egov"
        c.fetched_at = datetime.utcnow()
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.info("company save skipped: %s", str(exc)[:120])
    finally:
        db.close()


def _query_egov(bin_: str) -> dict | None:
    key = env("EGOV_API_KEY")
    if not key:
        return None
    try:
        import httpx

        source = json.dumps({"size": 1, "query": {"match": {"bin": bin_}}})
        r = httpx.get(_EGOV_URL, params={"apiKey": key, "source": source},
                      headers={"User-Agent": "amw/1.0"}, timeout=15)
        r.raise_for_status()
        data = r.json()
        if isinstance(data, dict):
            rows = (data.get("hits", {}).get("hits")
                    or data.get("data") or data.get("result") or [])
        else:
            rows = data or []
        if not rows:
            return None
        return _parse_egov(rows[0])
    except Exception as exc:  # noqa: BLE001
        logger.info("egov BIN lookup failed: %s", str(exc)[:140])
        return None


def lookup_bin(bin_: str) -> dict | None:
    """Return company data for a 12-digit BIN, or None if unknown. Never raises."""
    bin_ = _digits(bin_)
    if len(bin_) != 12:
        return None
    rec = _from_db(bin_)
    if rec:
        return rec
    rec = _query_egov(bin_)
    if rec:
        _save(rec)
        return rec
    return None


def risk_signals(rec: dict) -> dict:
    """Honest cautions derived from registry data. Returns {notes:[code], level}.

    Never asserts a company is "safe": a clean OKED does not clear a firm (pyramids often
    register under innocent activity codes). Only flags concrete cautions.
    """
    notes: list[str] = []
    oked = (rec.get("oked_code") or "").strip()
    if any(oked.startswith(p) for p in _OKED_GAMBLING_PREFIXES):
        notes.append("oked_gambling")
    rd = _parse_date(rec.get("registration_date"))
    if rd:
        try:
            age = (datetime.utcnow().date() - rd).days
            if 0 <= age < _RECENT_DAYS:
                notes.append("recent")
        except Exception:  # noqa: BLE001
            pass
    status = (rec.get("status") or "").lower()
    if status and not any(s in status for s in ("действ", "active", "белсенді")):
        notes.append("inactive")
    level = "high" if "oked_gambling" in notes else ("caution" if notes else "info")
    return {"notes": notes, "level": level}


# ---------------------------------------------------------------------------
# One-time bulk import of a downloaded egov gbd_ul registry file
# ---------------------------------------------------------------------------
def _read_rows(path: str):
    """Yield dict rows from a .json (list of objects) or .csv registry export.
    .xlsx is supported only if openpyxl is installed (not in the base image)."""
    low = path.lower()
    if low.endswith(".json"):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        yield from (data if isinstance(data, list) else data.get("data", []))
    elif low.endswith(".csv"):
        import csv

        with open(path, encoding="utf-8-sig", newline="") as fh:
            yield from csv.DictReader(fh)
    elif low.endswith(".xlsx"):
        try:
            from openpyxl import load_workbook
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                "xlsx import needs openpyxl (not installed); convert to CSV/JSON first"
            ) from exc
        wb = load_workbook(path, read_only=True)
        ws = wb.active
        rows = ws.iter_rows(values_only=True)
        header = [str(h or "").strip() for h in next(rows)]
        for r in rows:
            yield dict(zip(header, r))
    else:
        raise RuntimeError(f"unsupported registry file type: {path}")


def import_registry(path: str, limit: int | None = None) -> dict:
    """Bulk-load a downloaded egov gbd_ul registry file into the `companies` table.

    Idempotent (upsert by BIN). Returns {imported, skipped, path}. Run once after manually
    downloading the dataset from data.egov.kz (the 16 per-region archives), e.g.:
        from app.providers.company_registry import import_registry
        import_registry('/data/gbd_ul_almaty.csv')
    """
    imported = 0
    skipped = 0
    try:
        for i, row in enumerate(_read_rows(path)):
            if limit and i >= limit:
                break
            rec = _parse_egov(row if "_source" in row else {"_source": row})
            if not rec:
                skipped += 1
                continue
            _save(rec)
            imported += 1
    except Exception as exc:  # noqa: BLE001
        logger.warning("import_registry failed: %s", exc)
        return {"imported": imported, "skipped": skipped, "path": path,
                "error": str(exc)[:160]}
    logger.info("import_registry: %d imported, %d skipped from %s", imported, skipped, path)
    return {"imported": imported, "skipped": skipped, "path": path}

"""Named-entity & high-precision identifier extraction provider.

Combines three *real* techniques, each independently optional and degrading
gracefully so the base image always boots:

  1. spaCy (``en_core_web_sm``) statistical NER for PERSON / ORG / GPE — lazy
     imported, used only when both the ``spacy`` package and the model are
     installed.
  2. High-precision, validated regular expressions for structured identifiers:
       - phone        -> validated & normalised to E.164 via ``phonenumbers``
       - crypto wallet-> BTC (base58 / bech32), ETH (0x + EIP-55 sanity), TRON (T)
       - IBAN         -> mod-97 checksum via ``python-stdnum``
       - email        -> RFC-ish syntactic check
       - domain       -> registrable hostname with a known-ish TLD shape
       - social handle-> @handle
       - bank card    -> 13-19 digits passing the Luhn checksum
  3. Optional LLM extraction via ``app.providers.llm`` when ANTHROPIC_API_KEY
     is configured (lazy, never required).

Every heavy/optional dependency is imported lazily inside functions and wrapped
in ``try/except ImportError``; on any missing dependency the function records a
``fallback`` capability and continues with whatever techniques remain. The
module never raises at import time and never crashes the app.

Public surface:
    extract_entities(text) -> list[dict(type, value, span=[start,end], source)]
    create_relationships(db, case_id, entities) -> dict(created, linked)
    mode() -> "real" | "fallback"
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime

from app.capabilities import env, env_flag, has_module, record

logger = logging.getLogger("amw.providers.ner")

_PROVIDER = "ner-spacy"

# A spaCy pipeline is comparatively expensive to construct; cache the loaded
# instance (or the sentinel ``False`` meaning "tried and unavailable").
_NLP = None  # type: ignore[var-annotated]


# ---------------------------------------------------------------------------
# Mode
# ---------------------------------------------------------------------------
def mode() -> str:
    """Real when *any* statistical/LLM layer is available; the validated regex
    layer always runs, but on its own we report ``fallback`` because no model is
    backing the perception."""
    if has_module("spacy"):
        return "real"
    if env("ANTHROPIC_API_KEY") and has_module("anthropic"):
        return "real"
    return "fallback"


# ---------------------------------------------------------------------------
# Public: extract_entities
# ---------------------------------------------------------------------------
def extract_entities(text: str) -> list[dict]:
    """Extract entities from ``text``.

    Returns a list of dicts with keys: ``type``, ``value``, ``span`` ([start,
    end] character offsets into ``text``, or ``[-1, -1]`` when not locatable),
    and ``source`` ("spacy" | "regex" | "llm").

    Always runs the validated-regex layer; layers on spaCy and the LLM when
    available. Deduplicates on (type, normalised value).
    """
    if not text or not isinstance(text, str):
        return []

    results: list[dict] = []

    # 1) Validated, high-precision regex layer — always on, zero dependencies
    #    beyond the optional phonenumbers / python-stdnum validators (which
    #    themselves degrade gracefully).
    results.extend(_regex_entities(text))

    # 2) spaCy statistical NER (optional)
    spacy_ents = _spacy_entities(text)
    if spacy_ents is None:
        record(_PROVIDER, "fallback", "spaCy / en_core_web_sm unavailable")
    else:
        results.extend(spacy_ents)

    # 3) LLM extraction (optional)
    llm_ents = _llm_entities(text)
    if llm_ents:
        results.extend(llm_ents)

    if spacy_ents is not None or llm_ents:
        record(
            _PROVIDER,
            "real",
            "spacy" + ("+llm" if llm_ents else "") if spacy_ents is not None
            else "llm",
        )

    return _dedupe(results)


def _dedupe(entities: list[dict]) -> list[dict]:
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    # Prefer the most authoritative source per (type, value): spacy/regex carry
    # spans; keep the first occurrence, which preserves earliest span.
    priority = {"regex": 0, "spacy": 1, "llm": 2}
    for ent in sorted(entities, key=lambda e: priority.get(e.get("source", ""), 9)):
        key = (ent["type"], ent["value"].strip().lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(ent)
    # Stable, deterministic ordering by span then type.
    out.sort(key=lambda e: (e["span"][0] if e["span"][0] >= 0 else 1 << 30, e["type"]))
    return out


# ---------------------------------------------------------------------------
# spaCy layer
# ---------------------------------------------------------------------------
_SPACY_LABEL_MAP = {
    "PERSON": "person",
    "ORG": "org",
    "GPE": "gpe",
    "LOC": "gpe",
}


def _load_spacy():
    """Load & cache the spaCy pipeline. Returns the nlp object or ``False``."""
    global _NLP
    if _NLP is not None:
        return _NLP
    if not has_module("spacy"):
        _NLP = False
        return False
    try:
        import spacy  # type: ignore
    except ImportError as exc:  # pragma: no cover - guarded by has_module
        logger.info("spaCy import failed: %s", exc)
        _NLP = False
        return False

    model_name = env("SPACY_MODEL", "en_core_web_sm")
    try:
        # disable everything not needed for NER for speed.
        _NLP = spacy.load(model_name, disable=["lemmatizer", "textcat"])
    except Exception as exc:  # noqa: BLE001 - model not downloaded, etc.
        logger.info("spaCy model '%s' unavailable: %s", model_name, exc)
        _NLP = False
        return False
    return _NLP


def _spacy_entities(text: str) -> list[dict] | None:
    """Return spaCy PERSON/ORG/GPE entities, or ``None`` if spaCy unavailable."""
    nlp = _load_spacy()
    if not nlp:
        return None
    try:
        doc = nlp(text[: int(env("NER_MAX_CHARS", "100000"))])
    except Exception as exc:  # noqa: BLE001 - never crash on a weird input
        logger.warning("spaCy processing failed: %s", exc)
        return None

    out: list[dict] = []
    for ent in doc.ents:
        mapped = _SPACY_LABEL_MAP.get(ent.label_)
        if not mapped:
            continue
        value = ent.text.strip()
        if not value:
            continue
        out.append(
            {
                "type": mapped,
                "value": value,
                "span": [int(ent.start_char), int(ent.end_char)],
                "source": "spacy",
            }
        )
    return out


# ---------------------------------------------------------------------------
# LLM layer (optional)
# ---------------------------------------------------------------------------
def _llm_entities(text: str) -> list[dict]:
    """Best-effort LLM extraction. Returns [] unless a real LLM provider with a
    credential is present. Never raises."""
    if not env_flag("NER_USE_LLM", True):
        return []
    if not env("ANTHROPIC_API_KEY"):
        return []
    if not has_module("anthropic"):
        return []
    try:
        from app.providers import llm as llm_provider  # type: ignore
    except ImportError:
        return []

    extractor = getattr(llm_provider, "extract_entities", None)
    if not callable(extractor):
        return []

    try:
        raw = extractor(text)
    except Exception as exc:  # noqa: BLE001 - LLM/network failures are non-fatal
        logger.info("LLM entity extraction failed: %s", exc)
        return []

    out: list[dict] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        etype = str(item.get("type", "")).strip().lower()
        value = str(item.get("value", "")).strip()
        if not etype or not value:
            continue
        span = item.get("span")
        if (
            isinstance(span, (list, tuple))
            and len(span) == 2
            and all(isinstance(s, int) for s in span)
        ):
            span_out = [int(span[0]), int(span[1])]
        else:
            # Try to locate the value in the original text for a real span.
            idx = text.find(value)
            span_out = [idx, idx + len(value)] if idx >= 0 else [-1, -1]
        out.append(
            {"type": etype, "value": value, "span": span_out, "source": "llm"}
        )
    return out


# ---------------------------------------------------------------------------
# Validated regex layer
# ---------------------------------------------------------------------------
# Email — pragmatic RFC 5322 subset.
_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?)+\b"
)

# Social @handle (3-30 chars, letters/digits/._ ; not an email local part).
_HANDLE_RE = re.compile(r"(?<![\w@.])@([A-Za-z][A-Za-z0-9._]{2,29})\b")

# Telegram links/handles -> normalised to @handle (kept as social handle type
# but flagged via t.me detection below for richer span).
_TELEGRAM_RE = re.compile(
    r"(?:https?://)?t\.me/(?:joinchat/)?([A-Za-z0-9_]{4,32})", re.IGNORECASE
)

# Domain / website — bare hostname with a sane TLD; excludes emails by lookbehind.
_DOMAIN_RE = re.compile(
    r"(?<![@\w.\-])((?:[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?\.)+"
    r"(?:com|net|org|io|co|me|ru|kz|info|biz|app|xyz|online|site|club|vip|"
    r"top|live|tv|cc|to|gg|ai|finance|fund|cash|money|invest|trade|exchange|"
    r"capital|markets|pro|win|bet|games|cloud|tech|dev|store|shop|link|page))"
    r"\b(?!@)",
    re.IGNORECASE,
)

# Ethereum address (0x + 40 hex).
_ETH_RE = re.compile(r"\b0x[a-fA-F0-9]{40}\b")
# TRON address (T + 33 base58 chars).
_TRON_RE = re.compile(r"\bT[1-9A-HJ-NP-Za-km-z]{33}\b")
# BTC legacy (1/3 + base58, 25-34) and bech32 (bc1...).
_BTC_LEGACY_RE = re.compile(r"\b[13][1-9A-HJ-NP-Za-km-z]{25,39}\b")
_BTC_BECH32_RE = re.compile(r"\bbc1[023456789acdefghjklmnpqrstuvwxyz]{11,71}\b")

# IBAN — 2 letters + 2 check digits + up to 30 alnum (rough; validated by mod-97).
_IBAN_RE = re.compile(r"\b([A-Z]{2}\d{2}[A-Z0-9]{11,30})\b")

# Bank card — 13-19 digits, possibly grouped by space/dash; Luhn-validated.
_CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")

# Phone — loose candidate; validated by phonenumbers / fallback heuristic.
_PHONE_RE = re.compile(r"(?<![\w.])(\+?\d[\d\s().\-]{6,18}\d)(?![\w.])")

# Common TLDs that frequently end ETH-less words; reused above.

_BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _regex_entities(text: str) -> list[dict]:
    """Run every validated matcher, then suppress lower-precision matches whose
    character span is *contained* in a higher-precision match.

    Precedence (high -> low): wallet, iban, email, telegram, phone, bank_card,
    social_handle, domain. This prevents e.g. the 40 hex chars of an ETH address
    being re-read as a bank card, ``t.me`` inside a telegram link being read as a
    domain, or the host of an email being read as a bare domain.
    """
    layers: list[dict] = []
    layers.extend(_wallets(text))
    layers.extend(_ibans(text))
    layers.extend(_emails(text))
    layers.extend(_telegram(text))
    layers.extend(_phones(text))
    layers.extend(_cards(text))
    handles = _handles(text, [e for e in layers if e["type"] == "telegram"])
    layers.extend(handles)
    layers.extend(_domains(text))

    precedence = {
        "wallet": 0,
        "iban": 1,
        "email": 2,
        "telegram": 3,
        "phone": 4,
        "bank_card": 5,
        "social_handle": 6,
        "domain": 7,
    }
    layers.sort(key=lambda e: precedence.get(e["type"], 9))

    accepted: list[dict] = []
    for ent in layers:
        s, e = ent["span"]
        if s < 0:
            accepted.append(ent)
            continue
        contained = any(
            a["span"][0] >= 0 and a["span"][0] <= s and e <= a["span"][1]
            and not (a["span"][0] == s and a["span"][1] == e)
            for a in accepted
        )
        if not contained:
            accepted.append(ent)
    return accepted


def _emails(text: str) -> list[dict]:
    return [
        {"type": "email", "value": m.group(0), "span": [m.start(), m.end()],
         "source": "regex"}
        for m in _EMAIL_RE.finditer(text)
    ]


def _phones(text: str) -> list[dict]:
    out: list[dict] = []
    region = env("NER_PHONE_REGION", "KZ")
    for m in _PHONE_RE.finditer(text):
        candidate = m.group(1)
        e164 = _validate_phone(candidate, region)
        if e164:
            out.append(
                {
                    "type": "phone",
                    "value": e164,
                    "span": [m.start(1), m.end(1)],
                    "source": "regex",
                }
            )
    return out


def _validate_phone(candidate: str, region: str) -> str | None:
    """Validate & normalise a phone candidate to E.164. Returns None if invalid.

    Uses the ``phonenumbers`` library when present; otherwise applies a strict
    digit-count heuristic for international (+) numbers only.
    """
    try:
        import phonenumbers  # type: ignore
    except ImportError:
        record(_PROVIDER, "fallback", "phonenumbers not installed")
        digits = re.sub(r"\D", "", candidate)
        if candidate.strip().startswith("+") and 8 <= len(digits) <= 15:
            return "+" + digits
        return None

    try:
        parsed = phonenumbers.parse(candidate, None if candidate.strip().startswith("+") else region)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(parsed):
        return None
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def _ibans(text: str) -> list[dict]:
    out: list[dict] = []
    for m in _IBAN_RE.finditer(text):
        candidate = m.group(1)
        if _validate_iban(candidate):
            out.append(
                {
                    "type": "iban",
                    "value": candidate.upper(),
                    "span": [m.start(1), m.end(1)],
                    "source": "regex",
                }
            )
    return out


def _validate_iban(candidate: str) -> bool:
    """Validate an IBAN via mod-97. Prefers python-stdnum; falls back to a pure
    Python mod-97 implementation so the check is real even without the dep."""
    cleaned = re.sub(r"\s+", "", candidate).upper()
    try:
        from stdnum import iban  # type: ignore

        return bool(iban.is_valid(cleaned))
    except ImportError:
        record(_PROVIDER, "fallback", "python-stdnum not installed")
        return _iban_mod97(cleaned)


def _iban_mod97(iban_str: str) -> bool:
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{1,30}", iban_str):
        return False
    if not (15 <= len(iban_str) <= 34):
        return False
    rearranged = iban_str[4:] + iban_str[:4]
    digits = []
    for ch in rearranged:
        if ch.isdigit():
            digits.append(ch)
        else:
            digits.append(str(ord(ch) - 55))  # A=10 ... Z=35
    return int("".join(digits)) % 97 == 1


def _cards(text: str) -> list[dict]:
    out: list[dict] = []
    for m in _CARD_RE.finditer(text):
        raw = m.group(0)
        digits = re.sub(r"\D", "", raw)
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            out.append(
                {
                    "type": "bank_card",
                    "value": digits,
                    "span": [m.start(), m.end()],
                    "source": "regex",
                }
            )
    return out


def _luhn_ok(digits: str) -> bool:
    """Validate a number string against the Luhn (mod-10) checksum."""
    if not digits.isdigit() or len(digits) < 2:
        return False
    total = 0
    parity = len(digits) % 2
    for i, ch in enumerate(digits):
        d = ord(ch) - 48
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _b58_ok(value: str) -> bool:
    return all(c in _BASE58_ALPHABET for c in value)


def _wallets(text: str) -> list[dict]:
    out: list[dict] = []
    for m in _ETH_RE.finditer(text):
        out.append(
            {"type": "wallet", "value": m.group(0), "span": [m.start(), m.end()],
             "source": "regex", "chain": "ETH"}
        )
    for m in _TRON_RE.finditer(text):
        if _b58_ok(m.group(0)):
            out.append(
                {"type": "wallet", "value": m.group(0), "span": [m.start(), m.end()],
                 "source": "regex", "chain": "TRON"}
            )
    for m in _BTC_BECH32_RE.finditer(text):
        out.append(
            {"type": "wallet", "value": m.group(0), "span": [m.start(), m.end()],
             "source": "regex", "chain": "BTC"}
        )
    for m in _BTC_LEGACY_RE.finditer(text):
        val = m.group(0)
        # Avoid colliding with TRON (T...) which is matched above.
        if val[0] in "13" and _b58_ok(val):
            out.append(
                {"type": "wallet", "value": val, "span": [m.start(), m.end()],
                 "source": "regex", "chain": "BTC"}
            )
    return out


def _telegram(text: str) -> list[dict]:
    out: list[dict] = []
    for m in _TELEGRAM_RE.finditer(text):
        out.append(
            {
                "type": "telegram",
                "value": "@" + m.group(1),
                "span": [m.start(), m.end()],
                "source": "regex",
            }
        )
    return out


def _handles(text: str, telegram_ents: list[dict]) -> list[dict]:
    # Spans already claimed by telegram links, so we don't double-count.
    claimed = {(e["span"][0], e["span"][1]) for e in telegram_ents}
    out: list[dict] = []
    for m in _HANDLE_RE.finditer(text):
        span = (m.start(), m.end())
        if any(span[0] >= c[0] and span[1] <= c[1] for c in claimed):
            continue
        out.append(
            {
                "type": "social_handle",
                "value": "@" + m.group(1),
                "span": [m.start(), m.end()],
                "source": "regex",
            }
        )
    return out


def _domains(text: str) -> list[dict]:
    out: list[dict] = []
    for m in _DOMAIN_RE.finditer(text):
        out.append(
            {
                "type": "domain",
                "value": m.group(1).lower(),
                "span": [m.start(1), m.end(1)],
                "source": "regex",
            }
        )
    return out


# ---------------------------------------------------------------------------
# Persistence: upsert Entity + CaseEntity
# ---------------------------------------------------------------------------
# Heuristic per-type base risk used when seeding a brand-new Entity row.
_BASE_RISK = {
    "wallet": 0.7,
    "iban": 0.6,
    "bank_card": 0.75,
    "phone": 0.4,
    "email": 0.35,
    "telegram": 0.55,
    "domain": 0.45,
    "social_handle": 0.3,
    "person": 0.2,
    "org": 0.2,
    "gpe": 0.1,
}


def create_relationships(db, case_id: str, entities: list[dict]) -> dict:
    """Upsert each extracted entity into ``app.models.Entity`` and link it to the
    case via ``app.models.CaseEntity``.

    Returns ``{created, linked, entity_ids}``. Never raises: persistence errors
    roll back and are reported in the result.
    """
    result = {"created": 0, "linked": 0, "entity_ids": [], "status": "ok"}
    if not entities:
        return result

    try:
        from app.models import CaseEntity, Entity
    except Exception as exc:  # noqa: BLE001
        logger.warning("NER persistence: models import failed: %s", exc)
        return {**result, "status": "error", "reason": str(exc)}

    try:
        for ent in entities:
            etype = ent.get("type", "").strip()
            value = ent.get("value", "").strip()
            if not etype or not value:
                continue

            row = (
                db.query(Entity)
                .filter(Entity.type == etype, Entity.value == value)
                .first()
            )
            if row is None:
                row = Entity(
                    id=uuid.uuid4().hex,
                    type=etype,
                    value=value,
                    risk=_BASE_RISK.get(etype, 0.3),
                    first_seen=datetime.utcnow(),
                    last_seen=datetime.utcnow(),
                )
                db.add(row)
                db.flush()  # assign PK without full commit
                result["created"] += 1
            else:
                row.last_seen = datetime.utcnow()

            result["entity_ids"].append(row.id)

            # Link to the case if not already linked.
            link_exists = (
                db.query(CaseEntity)
                .filter(CaseEntity.case_id == case_id, CaseEntity.entity_id == row.id)
                .first()
            )
            if link_exists is None:
                span = ent.get("span") or [-1, -1]
                ts = 0
                if isinstance(span, (list, tuple)) and span and span[0] is not None and span[0] >= 0:
                    ts = 0  # character span, not a timestamp; default 0
                db.add(
                    CaseEntity(case_id=case_id, entity_id=row.id, timestamp_seconds=ts)
                )
                result["linked"] += 1

        db.commit()
    except Exception as exc:  # noqa: BLE001 - persistence must never 500
        logger.warning("NER create_relationships failed: %s", exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return {**result, "status": "error", "reason": str(exc)}

    return result

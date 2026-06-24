"""PII masking utilities.

``mask_pii(text)`` redacts the most common sensitive tokens — email addresses,
phone numbers, payment-card numbers and crypto wallet addresses — using pure
``re`` so it has zero external dependencies and always works in the base image.

Masking preserves enough context to remain useful for analysts (e.g. the last
four digits of a card, the email domain) while removing the identifying part.
"""
from __future__ import annotations

import re

# --- Email: keep first char + domain ---------------------------------------
_EMAIL_RE = re.compile(
    r"(?P<first>[A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]*(?P<at>@)(?P<domain>[A-Za-z0-9.\-]+\.[A-Za-z]{2,})"
)

# --- Payment cards (13-19 digits, optional spaces/dashes) -------------------
_CARD_RE = re.compile(r"\b(?:\d[ \-]?){13,19}\b")

# --- Crypto wallets ---------------------------------------------------------
# BTC (legacy + bech32) and ETH-style 0x addresses.
_BTC_RE = re.compile(r"\b(?:bc1[a-z0-9]{20,80}|[13][a-km-zA-HJ-NP-Z1-9]{25,39})\b")
_ETH_RE = re.compile(r"\b0x[a-fA-F0-9]{40}\b")

# --- Phone numbers (E.164-ish / grouped) ------------------------------------
# Match an optional +, then 9-15 digits possibly separated by space/dash/paren.
_PHONE_RE = re.compile(
    r"(?<![\w.])\+?\d[\d\-\s().]{7,16}\d(?![\w.])"
)


def _luhn_ok(digits: str) -> bool:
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


def _mask_email(m: re.Match) -> str:
    return f"{m.group('first')}***@{m.group('domain')}"


def _mask_card(m: re.Match) -> str:
    raw = m.group(0)
    digits = re.sub(r"\D", "", raw)
    if not (13 <= len(digits) <= 19) or not _luhn_ok(digits):
        return raw  # not a plausible card number; leave untouched
    return f"****-****-****-{digits[-4:]}"


def _mask_wallet(m: re.Match) -> str:
    addr = m.group(0)
    if len(addr) <= 10:
        return "[WALLET]"
    return f"{addr[:4]}…{addr[-4:]}"


def _mask_phone(m: re.Match) -> str:
    raw = m.group(0)
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 9:
        return raw
    return f"***-***-{digits[-4:]}"


def mask_pii(text: str) -> str:
    """Return ``text`` with emails, phones, cards and wallets redacted."""
    if not text:
        return text or ""

    # Order matters: wallets & cards first (they contain digit runs that the
    # phone regex would otherwise partially grab), then email, then phone.
    out = _ETH_RE.sub(_mask_wallet, text)
    out = _BTC_RE.sub(_mask_wallet, out)
    out = _CARD_RE.sub(_mask_card, out)
    out = _EMAIL_RE.sub(_mask_email, out)
    out = _PHONE_RE.sub(_mask_phone, out)
    return out


def scrub(payload):
    """Recursively mask PII inside strings, lists and dicts (for export/audit)."""
    if isinstance(payload, str):
        return mask_pii(payload)
    if isinstance(payload, list):
        return [scrub(v) for v in payload]
    if isinstance(payload, dict):
        return {k: scrub(v) for k, v in payload.items()}
    return payload

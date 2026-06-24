"""Tests for the NER / identifier-extraction provider.

These pass WITHOUT the optional heavy deps (spaCy model, anthropic) installed.
The validated-regex layer (Luhn, IBAN mod-97, phone E.164) is exercised fully
offline; the spaCy and LLM layers are asserted via monkeypatching.
"""
from __future__ import annotations

import sys
import types

import pytest

from app.providers import ner


# ---------------------------------------------------------------------------
# Luhn (bank card)
# ---------------------------------------------------------------------------
def test_luhn_valid_and_invalid():
    # Well-known Luhn-valid test PANs.
    assert ner._luhn_ok("4242424242424242")  # Visa test
    assert ner._luhn_ok("4111111111111111")  # Visa test
    assert ner._luhn_ok("5555555555554444")  # Mastercard test
    assert ner._luhn_ok("79927398713")       # canonical Luhn example
    # Break the checksum.
    assert not ner._luhn_ok("4242424242424241")
    assert not ner._luhn_ok("1234567890123456")
    assert not ner._luhn_ok("")
    assert not ner._luhn_ok("4")


def test_card_extraction_only_luhn_valid():
    text = "pay to 4242 4242 4242 4242 not to 1234 5678 9012 3456"
    ents = ner.extract_entities(text)
    cards = [e for e in ents if e["type"] == "bank_card"]
    values = {c["value"] for c in cards}
    assert "4242424242424242" in values
    assert "1234567890123456" not in values


# ---------------------------------------------------------------------------
# IBAN mod-97
# ---------------------------------------------------------------------------
def test_iban_mod97_pure_python():
    # Real, checksum-valid IBANs.
    assert ner._iban_mod97("GB82WEST12345698765432")
    assert ner._iban_mod97("DE89370400440532013000")
    assert ner._iban_mod97("FR1420041010050500013M02606")
    # Tamper with one digit -> must fail mod-97.
    assert not ner._iban_mod97("GB82WEST12345698765431")
    assert not ner._iban_mod97("DE89370400440532013001")
    assert not ner._iban_mod97("XX00")


def test_iban_validate_prefers_stdnum_else_pure(monkeypatch):
    # Force the pure-python path even if stdnum is present, by simulating ImportError.
    real_import = __import__

    def fake_import(name, *args, **kwargs):
        if name == "stdnum" or name.startswith("stdnum."):
            raise ImportError("no stdnum")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    assert ner._validate_iban("GB82 WEST 1234 5698 7654 32")
    assert not ner._validate_iban("GB82 WEST 1234 5698 7654 31")


def test_iban_extraction():
    text = "Wire to DE89370400440532013000 today."
    ents = ner.extract_entities(text)
    ibans = [e for e in ents if e["type"] == "iban"]
    assert any(e["value"] == "DE89370400440532013000" for e in ibans)


# ---------------------------------------------------------------------------
# Phone (E.164)
# ---------------------------------------------------------------------------
def test_phone_fallback_without_lib(monkeypatch):
    # Simulate phonenumbers not installed -> heuristic accepts +-prefixed only.
    real_import = __import__

    def fake_import(name, *args, **kwargs):
        if name == "phonenumbers":
            raise ImportError("no phonenumbers")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    assert ner._validate_phone("+1 415 555 2671", "US") == "+14155552671"
    # No leading + and no lib -> rejected by heuristic.
    assert ner._validate_phone("415 555 2671", "US") is None


def test_phone_with_lib_if_present():
    # Only run the real-lib assertion when phonenumbers is actually installed.
    if not ner.has_module("phonenumbers"):
        pytest.skip("phonenumbers not installed")
    assert ner._validate_phone("+1 415 555 2671", "US") == "+14155552671"
    # Invalid number rejected.
    assert ner._validate_phone("+1 000 000 0000", "US") is None


def test_phone_extraction_e164():
    if not ner.has_module("phonenumbers"):
        pytest.skip("phonenumbers not installed")
    text = "Call me at +1 415 555 2671 or text."
    ents = ner.extract_entities(text)
    phones = [e for e in ents if e["type"] == "phone"]
    assert any(e["value"] == "+14155552671" for e in phones)


# ---------------------------------------------------------------------------
# Wallets, email, domain, handles, telegram
# ---------------------------------------------------------------------------
def test_wallet_eth():
    text = "send to 0x52908400098527886E0F7030069857D2E4169EE7 now"
    ents = ner.extract_entities(text)
    wallets = [e for e in ents if e["type"] == "wallet"]
    assert any(e["value"].lower() == "0x52908400098527886e0f7030069857d2e4169ee7" for e in wallets)


def test_wallet_tron_and_btc():
    text = (
        "TRON TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t and "
        "BTC bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq"
    )
    ents = ner.extract_entities(text)
    chains = {e.get("chain") for e in ents if e["type"] == "wallet"}
    assert "TRON" in chains
    assert "BTC" in chains


def test_email_and_domain():
    text = "Contact fraud@scam-site.io via the portal scam-site.io please"
    ents = ner.extract_entities(text)
    assert any(e["type"] == "email" and e["value"] == "fraud@scam-site.io" for e in ents)
    assert any(e["type"] == "domain" and e["value"] == "scam-site.io" for e in ents)


def test_telegram_and_handle():
    text = "Join https://t.me/scamchannel and follow @bigboss for tips"
    ents = ner.extract_entities(text)
    assert any(e["type"] == "telegram" and e["value"] == "@scamchannel" for e in ents)
    assert any(e["type"] == "social_handle" and e["value"] == "@bigboss" for e in ents)


def test_span_offsets_point_to_value():
    text = "email a@b.com here"
    ents = ner.extract_entities(text)
    email = next(e for e in ents if e["type"] == "email")
    s, e = email["span"]
    assert text[s:e] == "a@b.com"


# ---------------------------------------------------------------------------
# Mode + spaCy / LLM layers (monkeypatched)
# ---------------------------------------------------------------------------
def test_mode_fallback_without_optional(monkeypatch):
    monkeypatch.setattr(ner, "has_module", lambda *names: False)
    monkeypatch.setattr(ner, "env", lambda name, default="": default)
    assert ner.mode() == "fallback"


def test_mode_real_with_spacy(monkeypatch):
    monkeypatch.setattr(ner, "has_module", lambda *names: "spacy" in names)
    assert ner.mode() == "real"


def test_spacy_entities_real_branch(monkeypatch):
    """Monkeypatch a fake spaCy pipeline and assert PERSON/ORG/GPE extraction."""
    ner._NLP = None  # reset cache

    class _Ent:
        def __init__(self, text, label, start, end):
            self.text = text
            self.label_ = label
            self.start_char = start
            self.end_char = end

    class _Doc:
        ents = [
            _Ent("Alice Smith", "PERSON", 0, 11),
            _Ent("Acme Corp", "ORG", 16, 25),
            _Ent("Kazakhstan", "GPE", 29, 39),
        ]

    class _NLP:
        def __call__(self, text):
            return _Doc()

    fake_spacy = types.ModuleType("spacy")
    fake_spacy.load = lambda *a, **k: _NLP()
    monkeypatch.setitem(sys.modules, "spacy", fake_spacy)
    monkeypatch.setattr(ner, "has_module", lambda *names: "spacy" in names)

    ents = ner._spacy_entities("Alice Smith of Acme Corp in Kazakhstan")
    assert ents is not None
    types_found = {e["type"] for e in ents}
    assert types_found == {"person", "org", "gpe"}
    assert all(e["source"] == "spacy" for e in ents)
    ner._NLP = None  # cleanup


def test_spacy_entities_none_when_unavailable(monkeypatch):
    ner._NLP = None
    monkeypatch.setattr(ner, "has_module", lambda *names: False)
    assert ner._spacy_entities("text") is None


def test_llm_layer_disabled_without_key(monkeypatch):
    monkeypatch.setattr(ner, "env", lambda name, default="": default)
    monkeypatch.setattr(ner, "has_module", lambda *names: False)
    assert ner._llm_entities("buy crypto from @x") == []


def test_llm_layer_real_branch(monkeypatch):
    monkeypatch.setattr(ner, "env_flag", lambda name, default=True: True)
    monkeypatch.setattr(
        ner, "env", lambda name, default="": "sk-key" if name == "ANTHROPIC_API_KEY" else default
    )
    monkeypatch.setattr(ner, "has_module", lambda *names: "anthropic" in names)

    fake_llm = types.ModuleType("app.providers.llm")
    fake_llm.extract_entities = lambda text: [
        {"type": "person", "value": "Bob"},
        {"type": "org", "value": "EvilCo", "span": [0, 3]},
    ]
    monkeypatch.setitem(sys.modules, "app.providers.llm", fake_llm)

    ents = ner._llm_entities("Bob at EvilCo")
    assert {e["value"] for e in ents} == {"Bob", "EvilCo"}
    assert all(e["source"] == "llm" for e in ents)
    bob = next(e for e in ents if e["value"] == "Bob")
    # span located in text
    assert bob["span"][0] == 0


def test_dedupe_keeps_unique():
    ents = [
        {"type": "email", "value": "a@b.com", "span": [0, 7], "source": "regex"},
        {"type": "email", "value": "A@B.com", "span": [10, 17], "source": "llm"},
    ]
    out = ner._dedupe(ents)
    assert len(out) == 1


# ---------------------------------------------------------------------------
# Persistence (graceful, in-memory SQLite)
# ---------------------------------------------------------------------------
def test_create_relationships_inmemory():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base
    import app.models  # noqa: F401  ensure tables registered

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    try:
        from app.models import Case, Video, Account, Campaign  # noqa: F401

        # Minimal rows to satisfy FK targets (FKs are string refs; sqlite ok).
        acc = Account(id="acc1", username="u", display_name="d", platform="tiktok")
        db.add(acc)
        vid = Video(id="vid1", title="t", platform="tiktok", account_id="acc1")
        db.add(vid)
        case = Case(id="case1", video_id="vid1", category="scam")
        db.add(case)
        db.commit()

        entities = [
            {"type": "wallet", "value": "0xabc", "span": [0, 5], "source": "regex"},
            {"type": "email", "value": "x@y.com", "span": [6, 13], "source": "regex"},
        ]
        res = ner.create_relationships(db, "case1", entities)
        assert res["status"] == "ok"
        assert res["created"] == 2
        assert res["linked"] == 2

        # Idempotent: re-running links nothing new and creates nothing new.
        res2 = ner.create_relationships(db, "case1", entities)
        assert res2["created"] == 0
        assert res2["linked"] == 0
    finally:
        db.close()

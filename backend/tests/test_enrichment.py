"""Tests for the real entity-enrichment package.

These pass WITHOUT the optional deps (python-whois / dnspython / telethon) and
without network access: they assert that offline / missing-dependency paths
return ``unavailable`` (never fabricated data), and exercise the pure parsers
(SSL cert dict, DNS answer, RDAP body, Telegram channel) with stub objects.
"""
from __future__ import annotations

import sys
import types

from app.enrichment import crypto, domains, telegram_meta


# ---------------------------------------------------------------------------
# domains: normalization + pure parsers
# ---------------------------------------------------------------------------
def test_normalize_domain():
    assert domains.normalize_domain("https://Example.com/path?x=1") == "example.com"
    assert domains.normalize_domain("user@Sub.Example.COM:8443") == "sub.example.com"
    assert domains.normalize_domain("") == ""


def test_parse_ssl_cert_sample():
    cert = {
        "subject": ((("commonName", "example.com"),),),
        "issuer": (
            (("commonName", "R3"),),
            (("organizationName", "Let's Encrypt"),),
        ),
        "serialNumber": "ABCD1234",
        "notBefore": "Jan  1 00:00:00 2099 GMT",
        "notAfter": "Apr  1 00:00:00 2099 GMT",
        "subjectAltName": (("DNS", "example.com"), ("DNS", "www.example.com")),
    }
    out = domains.parse_ssl_cert(cert)
    assert out["status"] == "ok"
    assert out["subject_cn"] == "example.com"
    assert out["issuer_cn"] == "R3"
    assert out["issuer_org"] == "Let's Encrypt"
    assert "www.example.com" in out["san"]
    assert out["days_remaining"] is not None and out["days_remaining"] > 0


def test_parse_ssl_cert_bad_input():
    assert domains.parse_ssl_cert("nope")["status"] == "unavailable"


def test_parse_dns_answer_mx_and_txt():
    class _MX:
        preference = 10

        def __str__(self):
            return "mail.example.com."

    mx = _MX()
    mx.exchange = "mail.example.com."
    assert domains.parse_dns_answer("MX", mx) == "10 mail.example.com"

    class _TXT:
        strings = [b"v=spf1 -all"]

    assert domains.parse_dns_answer("TXT", _TXT()) == "v=spf1 -all"


def test_parse_rdap_sample():
    body = {
        "handle": "EXAMPLE-DOM",
        "ldhName": "example.com",
        "status": ["client transfer prohibited"],
        "events": [
            {"eventAction": "registration", "eventDate": "1995-08-14T04:00:00Z"},
            {"eventAction": "expiration", "eventDate": "2030-08-13T04:00:00Z"},
        ],
        "entities": [
            {
                "roles": ["registrar"],
                "vcardArray": ["vcard", [["fn", {}, "text", "RegistrarCorp"]]],
            }
        ],
        "nameservers": [{"ldhName": "A.IANA-SERVERS.NET"}],
    }
    out = domains.parse_rdap(body)
    assert out["status"] == "ok"
    assert out["registrar"] == "RegistrarCorp"
    assert out["registration"].startswith("1995")
    assert "a.iana-servers.net" in out["nameservers"]


def test_whois_unavailable_without_module(monkeypatch):
    monkeypatch.setattr(domains, "has_module", lambda *n: False)
    out = domains.whois_lookup("example.com")
    assert out["status"] == "unavailable"
    assert "python-whois" in out["reason"]


def test_dns_unavailable_without_module(monkeypatch):
    monkeypatch.setattr(domains, "has_module", lambda *n: False)
    out = domains.dns_lookup("example.com")
    assert out["status"] == "unavailable"


def test_ssl_cert_offline_returns_unavailable(monkeypatch):
    # Point at a host:port that will not connect; assert unavailable, no fake data.
    monkeypatch.setenv("ENRICH_TIMEOUT", "1")
    out = domains.ssl_cert("invalid.invalid", port=9)
    assert out["status"] == "unavailable"
    assert "reason" in out


def test_enrich_domain_bad_value():
    out = domains.enrich_domain("")
    assert out["status"] == "unavailable"


# ---------------------------------------------------------------------------
# crypto: chain detection + gating + offline behavior
# ---------------------------------------------------------------------------
def test_detect_chain():
    assert crypto.detect_chain("0x" + "a" * 40) == "ethereum"
    assert crypto.detect_chain("1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa") == "bitcoin"
    assert crypto.detect_chain("bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq") == "bitcoin"
    assert crypto.detect_chain("TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t") == "tron"
    assert crypto.detect_chain("garbage") == "unknown"


def test_eth_disabled_without_key(monkeypatch):
    monkeypatch.delenv("ETHERSCAN_API_KEY", raising=False)
    out = crypto.enrich_eth("0x" + "b" * 40)
    assert out["status"] == "unavailable"
    assert "ETHERSCAN_API_KEY" in out["reason"]


def test_enrich_wallet_unknown_format():
    out = crypto.enrich_wallet("not-an-address")
    assert out["status"] == "unavailable"
    assert out["kind"] == "wallet"


def test_eth_real_branch_monkeypatched(monkeypatch):
    """With a key + a fake httpx, the real Etherscan branch returns ok."""
    monkeypatch.setenv("ETHERSCAN_API_KEY", "TESTKEY")

    class _Resp:
        def __init__(self, payload):
            self._p = payload
            self.status_code = 200

        def json(self):
            return self._p

    calls = {"n": 0}

    def _get(url, params=None, timeout=None, follow_redirects=None):
        action = (params or {}).get("action")
        if action == "balance":
            return _Resp({"status": "1", "result": str(2 * 10 ** 18)})
        if action == "txlist":
            return _Resp({"status": "1", "result": [{"timeStamp": "1500000000"}]})
        if action == "eth_getTransactionCount":
            return _Resp({"result": "0x5"})
        return _Resp({})

    fake_httpx = types.ModuleType("httpx")
    fake_httpx.get = _get
    monkeypatch.setitem(sys.modules, "httpx", fake_httpx)

    out = crypto.enrich_eth("0x" + "c" * 40)
    assert out["status"] == "ok"
    assert out["chain"] == "ethereum"
    assert out["balance"] == 2.0
    assert out["tx_count"] == 5
    assert out["first_seen"] is not None
    assert calls["n"] == 0  # sanity (unused)


def test_tron_offline_returns_unavailable(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("no network")

    fake_httpx = types.ModuleType("httpx")
    fake_httpx.get = _boom
    monkeypatch.setitem(sys.modules, "httpx", fake_httpx)
    out = crypto.enrich_tron("TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t")
    assert out["status"] == "unavailable"
    assert out["chain"] == "tron"


# ---------------------------------------------------------------------------
# telegram: normalization + gating + pure parser
# ---------------------------------------------------------------------------
def test_normalize_username():
    assert telegram_meta.normalize_username("https://t.me/somechannel") == "somechannel"
    assert telegram_meta.normalize_username("@somechannel") == "somechannel"
    assert telegram_meta.normalize_username("somechannel/123") == "somechannel"


def test_telegram_disabled_without_module(monkeypatch):
    monkeypatch.setattr(telegram_meta, "has_module", lambda *n: False)
    out = telegram_meta.enrich_channel("@scam_channel")
    assert out["status"] == "unavailable"
    assert "telethon" in out["reason"]


def test_telegram_disabled_without_credentials(monkeypatch):
    monkeypatch.setattr(telegram_meta, "has_module", lambda *n: True)
    monkeypatch.delenv("TELEGRAM_API_ID", raising=False)
    monkeypatch.delenv("TELEGRAM_API_HASH", raising=False)
    monkeypatch.delenv("TELEGRAM_SESSION", raising=False)
    out = telegram_meta.enrich_channel("@scam_channel")
    assert out["status"] == "unavailable"
    assert "TELEGRAM" in out["reason"]


def test_parse_full_channel_sample():
    from datetime import datetime, timezone

    class _Entity:
        id = 12345
        title = "Scam Signals"
        verified = False
        scam = True
        fake = False
        restricted = False
        date = datetime(2021, 5, 1, tzinfo=timezone.utc)

    class _FullChat:
        participants_count = 4200
        about = "Trust me bro"
        linked_chat_id = None

    class _Full:
        full_chat = _FullChat()

    out = telegram_meta.parse_full_channel("scamsignals", _Entity(), _Full())
    assert out["status"] == "ok"
    assert out["subscribers"] == 4200
    assert out["scam"] is True
    assert out["title"] == "Scam Signals"
    assert out["created"].startswith("2021")

"""Tests for the real geo-intelligence provider.

These pass WITHOUT the optional GeoIP database / dnspython network access. The
phone path is fully offline and REAL, so we assert that a UK number resolves to
the United Kingdom with sane coordinates from the bundled centroid file.

The UK assertion runs whether or not the ``phonenumbers`` library is installed:
with the library we exercise the real path; without it we exercise the offline
calling-code fallback table (which still resolves +44 -> GB).
"""
from __future__ import annotations

import sys
import types

from app.providers import geo


# ---------------------------------------------------------------------------
# Centroid file
# ---------------------------------------------------------------------------
def test_centroids_loaded_with_uk():
    centroids = geo._load_centroids()
    assert "GB" in centroids
    gb = centroids["GB"]
    assert gb["name"] == "United Kingdom"
    assert 49.0 < gb["lat"] < 61.0
    assert -9.0 < gb["lng"] < 2.0


# ---------------------------------------------------------------------------
# Phone — REAL, offline. Core requirement.
# ---------------------------------------------------------------------------
def test_geocode_phone_uk():
    # +44 20 7946 0958 is a valid London (UK) number.
    out = geo.geocode_phone("+442079460958")
    assert out["status"] == "ok"
    assert out["country_code"] == "GB"
    assert out["country"] == "United Kingdom"
    # Sane coordinates from the bundled centroid file.
    assert 49.0 < out["lat"] < 61.0
    assert -9.0 < out["lng"] < 2.0
    assert out["kind"] == "phone"


def test_geocode_phone_uk_fallback_without_phonenumbers(monkeypatch):
    """Even without phonenumbers, the offline calling-code table resolves +44."""
    monkeypatch.setattr(geo, "has_module", lambda *n: "phonenumbers" not in n)
    out = geo.geocode_phone("+442079460958")
    assert out["status"] == "ok"
    assert out["country_code"] == "GB"
    assert out["source"] == "calling-code"


def test_geocode_phone_us():
    out = geo.geocode_phone("+12015550123")
    assert out["status"] == "ok"
    assert out["country_code"] == "US"
    assert out["country"] == "United States"


def test_geocode_phone_kz():
    # +7 is shared between Russia and Kazakhstan. With the real ``phonenumbers``
    # library the +7701 prefix resolves to KZ; with the offline calling-code
    # fallback (no phonenumbers installed) the shared +7 resolves to RU. Both
    # are valid centroid resolutions.
    out = geo.geocode_phone("+77011234567")
    assert out["status"] == "ok"
    assert out["country_code"] in ("KZ", "RU")


def test_geocode_phone_empty():
    out = geo.geocode_phone("")
    assert out["status"] == "disabled"


def test_geocode_phone_unresolvable():
    out = geo.geocode_phone("not a phone")
    assert out["status"] in ("fallback", "disabled")
    assert out["lat"] is None


# ---------------------------------------------------------------------------
# IP — disabled gracefully without geoip2 / DB
# ---------------------------------------------------------------------------
def test_geocode_ip_disabled_without_module(monkeypatch):
    monkeypatch.setattr(geo, "has_module", lambda *n: False)
    out = geo.geocode_ip("8.8.8.8")
    assert out["status"] == "disabled"
    assert "geoip2" in out["reason"]


def test_geocode_ip_disabled_without_db(monkeypatch):
    monkeypatch.setattr(geo, "has_module", lambda *n: True)
    monkeypatch.delenv("GEOIP_DB_PATH", raising=False)
    out = geo.geocode_ip("8.8.8.8")
    assert out["status"] == "disabled"
    assert "GEOIP_DB_PATH" in out["reason"]


def test_geocode_ip_invalid_address():
    out = geo.geocode_ip("999.999.999.999")
    assert out["status"] == "disabled"
    assert "valid IP" in out["reason"]


def test_geocode_ip_real_branch_monkeypatched(monkeypatch, tmp_path):
    """With geoip2 stubbed + a DB file present, the real branch returns ok."""
    db = tmp_path / "GeoLite2-City.mmdb"
    db.write_bytes(b"stub")
    monkeypatch.setenv("GEOIP_DB_PATH", str(db))
    monkeypatch.setattr(geo, "has_module", lambda *n: True)
    geo._geoip_reader.cache_clear()

    class _Country:
        iso_code = "US"
        name = "United States"

    class _City:
        name = "Mountain View"

    class _Loc:
        latitude = 37.386
        longitude = -122.0838

    class _Subs:
        most_specific = types.SimpleNamespace(name="California")

        def __bool__(self):
            return True

    class _Resp:
        country = _Country()
        city = _City()
        location = _Loc()
        subdivisions = _Subs()

    class _Reader:
        def __init__(self, path):
            pass

        def city(self, ip):
            return _Resp()

    fake_db = types.ModuleType("geoip2.database")
    fake_db.Reader = _Reader
    fake_errors = types.ModuleType("geoip2.errors")
    fake_pkg = types.ModuleType("geoip2")
    fake_pkg.database = fake_db
    fake_pkg.errors = fake_errors
    monkeypatch.setitem(sys.modules, "geoip2", fake_pkg)
    monkeypatch.setitem(sys.modules, "geoip2.database", fake_db)
    monkeypatch.setitem(sys.modules, "geoip2.errors", fake_errors)

    try:
        out = geo.geocode_ip("8.8.8.8")
    finally:
        geo._geoip_reader.cache_clear()

    assert out["status"] == "ok"
    assert out["country_code"] == "US"
    assert abs(out["lat"] - 37.386) < 0.001
    assert out["city"] == "Mountain View"


# ---------------------------------------------------------------------------
# Domain — disabled gracefully without dnspython
# ---------------------------------------------------------------------------
def test_geocode_domain_disabled_without_module(monkeypatch):
    monkeypatch.setattr(geo, "has_module", lambda *n: False)
    out = geo.geocode_domain("example.com")
    assert out["status"] == "disabled"
    assert "dnspython" in out["reason"]


def test_geocode_domain_bad_value():
    out = geo.geocode_domain("")
    assert out["status"] == "disabled"


def test_normalize_host():
    assert geo._normalize_host("https://Example.com/path?x=1") == "example.com"
    assert geo._normalize_host("user@Sub.Example.COM:8443") == "sub.example.com"
    assert geo._normalize_host("not a host") == ""


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------
def test_resolve_dispatch_phone():
    out = geo.resolve("phone", "+442079460958")
    assert out["country_code"] == "GB"


def test_resolve_unsupported_type():
    out = geo.resolve("wallet", "x")
    assert out["status"] == "disabled"


def test_mode_is_str():
    assert geo.mode() in ("real", "fallback", "disabled")

"""Real geo-intelligence provider.

Three independent, gracefully-degrading resolvers:

  1. ``geocode_phone(number)`` — fully offline & REAL. Parses the number with
     the ``phonenumbers`` library (a base dependency), derives the ISO region
     code, and maps it to an approximate centroid from the bundled
     ``app/data/region_centroids.json``. When ``phonenumbers`` is missing it
     falls back to a small E.164 calling-code table so a country can still be
     guessed; only when neither path can resolve a region do we report
     ``disabled``.

  2. ``geocode_ip(ip)`` — uses MaxMind GeoLite2 via the ``geoip2`` package when
     ``GEOIP_DB_PATH`` points at a readable ``.mmdb`` database. Returns the
     city-level lat/lng straight from MaxMind. When the dep or the DB is absent
     it records a ``fallback``/``disabled`` capability and returns a graceful
     result (no fabricated coordinates).

  3. ``geocode_domain(domain)`` — resolves an A record via ``dnspython`` and
     then geolocates the resulting IP through ``geocode_ip``.

Every heavy/optional dependency is imported lazily inside functions and wrapped
in ``try/except ImportError``. The module never raises at import time and never
crashes the app. All public functions return a plain ``dict`` with a stable
shape::

    {"status": "ok"|"fallback"|"disabled",
     "lat": float|None, "lng": float|None,
     "country": str|None, "country_code": str|None,
     "region": str|None, "source": str, "reason": str (when not ok)}
"""
from __future__ import annotations

import functools
import ipaddress
import json
import logging
import os
import re

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.providers.geo")

_PROVIDER = "geo"

# Path to the bundled centroid table (sibling ``data`` directory of ``app``).
_CENTROIDS_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "region_centroids.json",
)

# Minimal offline E.164 calling-code -> ISO region fallback, used only when the
# ``phonenumbers`` library is not installed. Covers the common cases; the real
# path (phonenumbers) handles the full plan.
_CALLING_CODE_TO_REGION: dict[str, str] = {
    "1": "US", "7": "RU", "20": "EG", "27": "ZA", "30": "GR", "31": "NL",
    "32": "BE", "33": "FR", "34": "ES", "39": "IT", "40": "RO", "41": "CH",
    "43": "AT", "44": "GB", "45": "DK", "46": "SE", "47": "NO", "48": "PL",
    "49": "DE", "51": "PE", "52": "MX", "54": "AR", "55": "BR", "56": "CL",
    "57": "CO", "58": "VE", "60": "MY", "61": "AU", "62": "ID", "63": "PH",
    "64": "NZ", "65": "SG", "66": "TH", "81": "JP", "82": "KR", "84": "VN",
    "86": "CN", "90": "TR", "91": "IN", "92": "PK", "98": "IR",
    "212": "MA", "234": "NG", "254": "KE", "351": "PT", "353": "IE",
    "375": "BY", "380": "UA", "420": "CZ", "880": "BD",
    "971": "AE", "966": "SA", "972": "IL", "964": "IQ",
    "994": "AZ", "995": "GE", "374": "AM",
    "992": "TJ", "993": "TM", "996": "KG", "998": "UZ",
}


def mode() -> str:
    """``real`` whenever any real backend is available.

    The phone resolver is always real (offline, library-backed) once the
    centroid file is present, so we report ``real`` if either phonenumbers or a
    GeoIP database is usable; otherwise ``fallback``."""
    if has_module("phonenumbers") and _load_centroids():
        return "real"
    if env("GEOIP_DB_PATH") and has_module("geoip2") and os.path.isfile(env("GEOIP_DB_PATH")):
        return "real"
    return "fallback"


# ---------------------------------------------------------------------------
# Centroid table
# ---------------------------------------------------------------------------
@functools.lru_cache(maxsize=1)
def _load_centroids() -> dict:
    """Load & cache the bundled region centroid table. Returns ``{}`` on error."""
    try:
        with open(_CENTROIDS_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return {}
        # Normalise keys to upper-case ISO codes.
        return {str(k).upper(): v for k, v in data.items() if isinstance(v, dict)}
    except (OSError, ValueError) as exc:  # missing / malformed file
        logger.warning("geo: could not load centroids: %s", exc)
        return {}


def _centroid_for(region_code: str | None) -> dict | None:
    """Return ``{lat, lng, name}`` for an ISO-3166 alpha-2 region, or ``None``."""
    if not region_code:
        return None
    return _load_centroids().get(region_code.upper())


def _disabled(kind: str, reason: str) -> dict:
    return {
        "status": "disabled",
        "lat": None,
        "lng": None,
        "country": None,
        "country_code": None,
        "region": None,
        "kind": kind,
        "source": "none",
        "reason": reason,
    }


# ---------------------------------------------------------------------------
# Phone — fully offline, REAL
# ---------------------------------------------------------------------------
def geocode_phone(number: str) -> dict:
    """Resolve an international phone number to an approximate centroid.

    Uses ``phonenumbers`` (offline) to derive the ISO region, then maps it to a
    bundled centroid. Returns a dict with ``lat``, ``lng``, ``country`` and
    ``region`` (country name). Never raises.
    """
    if not number or not isinstance(number, str):
        return _disabled("phone", "empty number")

    region_code = _phone_region(number)
    if not region_code:
        record(_PROVIDER, "fallback", "phone region not resolvable")
        return {
            "status": "fallback",
            "lat": None,
            "lng": None,
            "country": None,
            "country_code": None,
            "region": None,
            "kind": "phone",
            "source": "phonenumbers" if has_module("phonenumbers") else "calling-code",
            "reason": "could not determine region for number",
        }

    centroid = _centroid_for(region_code)
    if centroid is None:
        record(_PROVIDER, "fallback", f"no centroid for region {region_code}")
        return {
            "status": "fallback",
            "lat": None,
            "lng": None,
            "country": None,
            "country_code": region_code,
            "region": None,
            "kind": "phone",
            "source": "phonenumbers",
            "reason": f"no centroid bundled for region {region_code}",
        }

    record(_PROVIDER, "real", "phonenumbers offline" if has_module("phonenumbers") else "calling-code offline")
    return {
        "status": "ok",
        "lat": float(centroid["lat"]),
        "lng": float(centroid["lng"]),
        "country": centroid.get("name"),
        "country_code": region_code,
        "region": centroid.get("name"),
        "kind": "phone",
        "source": "phonenumbers" if has_module("phonenumbers") else "calling-code",
    }


def _phone_region(number: str) -> str | None:
    """Return ISO-3166 alpha-2 region code for ``number``, or ``None``.

    Real path: ``phonenumbers``. Fallback: a calling-code prefix table over the
    bare E.164 digits.
    """
    try:
        import phonenumbers  # type: ignore
    except ImportError:
        record(_PROVIDER, "fallback", "phonenumbers not installed")
        return _region_from_calling_code(number)

    candidate = number.strip()
    try:
        # ``None`` region forces +CC parsing; if no leading +, we still try and
        # then fall back to the prefix table.
        parsed = phonenumbers.parse(candidate, None)
    except phonenumbers.NumberParseException:
        return _region_from_calling_code(number)

    region = phonenumbers.region_code_for_number(parsed)
    if region:
        return region.upper()
    # Region could be ambiguous (e.g. NANP) — derive from country code.
    cc = getattr(parsed, "country_code", None)
    if cc is not None:
        return _CALLING_CODE_TO_REGION.get(str(cc))
    return _region_from_calling_code(number)


def _region_from_calling_code(number: str) -> str | None:
    digits = re.sub(r"\D", "", number)
    if not digits:
        return None
    # Longest-prefix match against known calling codes (1..4 digits).
    for length in (4, 3, 2, 1):
        prefix = digits[:length]
        if prefix in _CALLING_CODE_TO_REGION:
            return _CALLING_CODE_TO_REGION[prefix]
    return None


# ---------------------------------------------------------------------------
# IP — MaxMind GeoLite2 via geoip2
# ---------------------------------------------------------------------------
def geocode_ip(ip: str) -> dict:
    """Geolocate an IP address using MaxMind GeoLite2 (``geoip2``).

    Requires ``GEOIP_DB_PATH`` to point at a readable ``.mmdb`` and the
    ``geoip2`` package. Returns a graceful ``disabled``/``fallback`` result when
    unavailable. Never raises.
    """
    if not ip or not isinstance(ip, str):
        return _disabled("ip", "empty ip")

    try:
        ipaddress.ip_address(ip.strip())
    except ValueError:
        return _disabled("ip", f"not a valid IP: {ip}")

    if not has_module("geoip2"):
        record(_PROVIDER, "disabled", "geoip2 not installed")
        return _disabled("ip", "geoip2 not installed")

    db_path = env("GEOIP_DB_PATH")
    if not db_path:
        record(_PROVIDER, "disabled", "GEOIP_DB_PATH not set")
        return _disabled("ip", "GEOIP_DB_PATH not set")
    if not os.path.isfile(db_path):
        record(_PROVIDER, "disabled", f"GeoIP DB not found at {db_path}")
        return _disabled("ip", f"GeoIP DB not found at {db_path}")

    try:
        import geoip2.database  # type: ignore
        import geoip2.errors  # type: ignore
    except ImportError:
        record(_PROVIDER, "disabled", "geoip2 import failed")
        return _disabled("ip", "geoip2 import failed")

    try:
        reader = _geoip_reader(db_path)
        resp = reader.city(ip.strip())
    except Exception as exc:  # noqa: BLE001 - missing address / bad DB / etc.
        # geoip2.errors.AddressNotFoundError and others are non-fatal.
        record(_PROVIDER, "fallback", f"geoip lookup failed: {exc}")
        return {
            "status": "fallback",
            "lat": None,
            "lng": None,
            "country": None,
            "country_code": None,
            "region": None,
            "kind": "ip",
            "source": "geoip2",
            "reason": f"address not found / lookup failed: {exc}",
        }

    loc = resp.location
    country_code = (resp.country.iso_code or "").upper() or None
    lat = float(loc.latitude) if loc.latitude is not None else None
    lng = float(loc.longitude) if loc.longitude is not None else None

    # Fall back to a bundled centroid if MaxMind has no city-level coordinates.
    if (lat is None or lng is None) and country_code:
        centroid = _centroid_for(country_code)
        if centroid:
            lat = float(centroid["lat"])
            lng = float(centroid["lng"])

    record(_PROVIDER, "real", "geoip2 maxmind")
    subdivision = None
    if resp.subdivisions and resp.subdivisions.most_specific:
        subdivision = resp.subdivisions.most_specific.name

    return {
        "status": "ok",
        "lat": lat,
        "lng": lng,
        "country": resp.country.name,
        "country_code": country_code,
        "region": resp.city.name or subdivision or resp.country.name,
        "city": resp.city.name,
        "subdivision": subdivision,
        "kind": "ip",
        "source": "geoip2",
    }


@functools.lru_cache(maxsize=4)
def _geoip_reader(db_path: str):
    """Open & cache a geoip2 Reader for the database path."""
    import geoip2.database  # type: ignore

    return geoip2.database.Reader(db_path)


# ---------------------------------------------------------------------------
# Domain — A record via dnspython, then geocode_ip
# ---------------------------------------------------------------------------
def geocode_domain(domain: str) -> dict:
    """Resolve a domain's A record (``dnspython``) and geolocate that IP.

    Returns a graceful result when dnspython is missing, resolution fails, or
    the downstream IP geolocation is unavailable. Never raises.
    """
    if not domain or not isinstance(domain, str):
        return _disabled("domain", "empty domain")

    host = _normalize_host(domain)
    if not host:
        return _disabled("domain", f"could not parse host from {domain!r}")

    if not has_module("dns"):
        record(_PROVIDER, "disabled", "dnspython not installed")
        return _disabled("domain", "dnspython not installed")

    try:
        import dns.resolver  # type: ignore
    except ImportError:
        record(_PROVIDER, "disabled", "dnspython import failed")
        return _disabled("domain", "dnspython import failed")

    ip = None
    try:
        resolver = dns.resolver.Resolver()
        timeout = float(env("GEO_DNS_TIMEOUT", "5") or "5")
        resolver.lifetime = timeout
        resolver.timeout = timeout
        answer = resolver.resolve(host, "A")
        for record_a in answer:
            ip = record_a.to_text()
            if ip:
                break
    except Exception as exc:  # noqa: BLE001 - NXDOMAIN, timeout, no answer …
        record(_PROVIDER, "fallback", f"dns resolution failed: {exc}")
        return {
            "status": "fallback",
            "lat": None,
            "lng": None,
            "country": None,
            "country_code": None,
            "region": None,
            "kind": "domain",
            "source": "dnspython",
            "reason": f"DNS resolution failed for {host}: {exc}",
        }

    if not ip:
        return {
            "status": "fallback",
            "lat": None,
            "lng": None,
            "country": None,
            "country_code": None,
            "region": None,
            "kind": "domain",
            "source": "dnspython",
            "reason": f"no A record for {host}",
        }

    geo = geocode_ip(ip)
    geo["kind"] = "domain"
    geo["host"] = host
    geo["resolved_ip"] = ip
    geo["source"] = "dnspython+geoip2"
    return geo


def _normalize_host(value: str) -> str:
    """Extract a bare hostname from a URL/domain/email-ish string."""
    v = value.strip().lower()
    if not v:
        return ""
    # Strip scheme.
    v = re.sub(r"^[a-z][a-z0-9+.\-]*://", "", v)
    # Strip userinfo.
    if "@" in v:
        v = v.split("@", 1)[1]
    # Strip path / query / fragment.
    v = re.split(r"[/?#]", v, 1)[0]
    # Strip port.
    v = v.split(":", 1)[0]
    # Validate as a hostname.
    if re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", v):
        return v
    return ""


# ---------------------------------------------------------------------------
# Dispatcher used by the router
# ---------------------------------------------------------------------------
def resolve(kind: str, value: str) -> dict:
    """Dispatch by ``kind`` (``phone`` | ``ip`` | ``domain``)."""
    k = (kind or "").strip().lower()
    if k == "phone":
        return geocode_phone(value)
    if k == "ip":
        return geocode_ip(value)
    if k == "domain":
        return geocode_domain(value)
    return _disabled(k or "unknown", f"unsupported type: {kind!r}")

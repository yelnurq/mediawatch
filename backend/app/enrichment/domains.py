"""Domain / website enrichment.

Combines four *real* signals about a domain:

  * WHOIS  — registrar / creation / expiry, via the optional ``python-whois``
             package (base requirement, but still imported lazily/guarded).
  * RDAP   — registry data over HTTPS via httpx (no dependency beyond httpx).
  * DNS    — A/AAAA/MX/NS/TXT records via ``dnspython`` (base requirement).
  * SSL    — leaf certificate fetched with the stdlib ``ssl`` + ``socket``.

Every lookup has a timeout and is wrapped in ``try/except``; a failed or
unavailable source yields ``{"status": "unavailable", ...}`` for that section
rather than fabricated data. The combined result is always a dict with a
top-level ``status`` of ``ok`` (at least one source succeeded) or
``unavailable``.
"""
from __future__ import annotations

import logging
import socket
import ssl
from datetime import datetime, timezone
from urllib.parse import urlparse

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.enrichment.domains")

_PROVIDER = "enrich-domains"


def _timeout() -> float:
    try:
        return float(env("ENRICH_TIMEOUT", "12"))
    except ValueError:
        return 12.0


def normalize_domain(value: str) -> str:
    """Strip scheme / path / port / userinfo and return a bare hostname."""
    v = (value or "").strip()
    if not v:
        return ""
    if "://" not in v:
        v = "//" + v
    try:
        host = urlparse(v).hostname or ""
    except ValueError:
        return ""
    host = host.strip(". ").lower()
    return host


# ---------------------------------------------------------------------------
# WHOIS (python-whois)
# ---------------------------------------------------------------------------
def whois_lookup(domain: str) -> dict:
    if not has_module("whois"):
        return {"status": "unavailable", "reason": "python-whois not installed"}
    try:
        import whois  # type: ignore
    except ImportError as exc:  # pragma: no cover - guarded by has_module
        return {"status": "unavailable", "reason": f"import error: {exc}"}

    # python-whois does not expose a timeout parameter; guard with a socket
    # default timeout so a stuck WHOIS server cannot hang the request.
    prev = socket.getdefaulttimeout()
    socket.setdefaulttimeout(_timeout())
    try:
        data = whois.whois(domain)
    except Exception as exc:  # noqa: BLE001 - whois raises many ad-hoc errors
        logger.info("whois lookup failed for %s: %s", domain, exc)
        return {"status": "unavailable", "reason": f"whois error: {exc}"}
    finally:
        socket.setdefaulttimeout(prev)

    if data is None:
        return {"status": "unavailable", "reason": "no whois data"}

    def _first(val):
        if isinstance(val, (list, tuple)):
            return val[0] if val else None
        return val

    def _iso(val):
        v = _first(val)
        if isinstance(v, datetime):
            return v.isoformat()
        return str(v) if v else None

    out = {
        "status": "ok",
        "registrar": _first(data.get("registrar")),
        "creation_date": _iso(data.get("creation_date")),
        "expiration_date": _iso(data.get("expiration_date")),
        "updated_date": _iso(data.get("updated_date")),
        "name_servers": sorted({str(n).lower() for n in (data.get("name_servers") or []) if n}),
        "status_codes": data.get("status") if isinstance(data.get("status"), list) else (
            [data.get("status")] if data.get("status") else []
        ),
        "country": _first(data.get("country")),
        "org": _first(data.get("org")),
    }
    if not out["registrar"] and not out["creation_date"] and not out["name_servers"]:
        return {"status": "unavailable", "reason": "empty whois record"}
    return out


# ---------------------------------------------------------------------------
# RDAP (httpx)
# ---------------------------------------------------------------------------
def rdap_lookup(domain: str) -> dict:
    try:
        import httpx  # type: ignore
    except ImportError as exc:  # pragma: no cover - httpx is a base dep
        return {"status": "unavailable", "reason": f"httpx missing: {exc}"}

    base = env("RDAP_BASE", "https://rdap.org/domain/").rstrip("/")
    url = f"{base}/{domain}"
    try:
        resp = httpx.get(
            url,
            timeout=_timeout(),
            follow_redirects=True,
            headers={"Accept": "application/rdap+json"},
        )
    except Exception as exc:  # noqa: BLE001 - network / dns / tls errors
        logger.info("rdap lookup failed for %s: %s", domain, exc)
        return {"status": "unavailable", "reason": f"rdap error: {exc}"}

    if resp.status_code == 404:
        return {"status": "unavailable", "reason": "domain not found in RDAP"}
    if resp.status_code >= 400:
        return {"status": "unavailable", "reason": f"rdap http {resp.status_code}"}

    try:
        body = resp.json()
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "reason": f"rdap parse error: {exc}"}

    return parse_rdap(body)


def parse_rdap(body: dict) -> dict:
    """Extract registrar, events and statuses from an RDAP domain object."""
    if not isinstance(body, dict):
        return {"status": "unavailable", "reason": "rdap not an object"}

    events = {}
    for ev in body.get("events") or []:
        action = ev.get("eventAction")
        when = ev.get("eventDate")
        if action and when:
            events[action] = when

    registrar = None
    for ent in body.get("entities") or []:
        roles = ent.get("roles") or []
        if "registrar" in roles:
            # vcardArray: ["vcard", [ [ "fn", {}, "text", "Name" ], ... ]]
            vcard = ent.get("vcardArray")
            if isinstance(vcard, list) and len(vcard) > 1:
                for field in vcard[1]:
                    if isinstance(field, list) and field and field[0] == "fn":
                        registrar = field[-1]
                        break
            if registrar:
                break

    return {
        "status": "ok",
        "handle": body.get("handle"),
        "ldh_name": body.get("ldhName"),
        "registrar": registrar,
        "statuses": body.get("status") or [],
        "registration": events.get("registration"),
        "expiration": events.get("expiration"),
        "last_changed": events.get("last changed"),
        "nameservers": sorted(
            {(ns.get("ldhName") or "").lower() for ns in (body.get("nameservers") or []) if ns.get("ldhName")}
        ),
    }


# ---------------------------------------------------------------------------
# DNS (dnspython)
# ---------------------------------------------------------------------------
def dns_lookup(domain: str) -> dict:
    if not has_module("dns"):
        return {"status": "unavailable", "reason": "dnspython not installed"}
    try:
        import dns.resolver  # type: ignore
    except ImportError as exc:  # pragma: no cover - guarded by has_module
        return {"status": "unavailable", "reason": f"import error: {exc}"}

    resolver = dns.resolver.Resolver()
    resolver.lifetime = _timeout()
    resolver.timeout = _timeout()

    records: dict[str, list[str]] = {}
    any_ok = False
    for rtype in ("A", "AAAA", "MX", "NS", "TXT"):
        try:
            answers = resolver.resolve(domain, rtype)
        except Exception as exc:  # noqa: BLE001 - NXDOMAIN / NoAnswer / Timeout
            records[rtype] = []
            logger.debug("dns %s/%s: %s", domain, rtype, exc)
            continue
        vals = [parse_dns_answer(rtype, r) for r in answers]
        records[rtype] = [v for v in vals if v]
        if records[rtype]:
            any_ok = True

    if not any_ok:
        return {"status": "unavailable", "reason": "no DNS records resolved", "records": records}
    return {"status": "ok", "records": records}


def parse_dns_answer(rtype: str, rdata) -> str:
    """Render a single dnspython rdata object as a plain string."""
    try:
        if rtype == "MX":
            return f"{getattr(rdata, 'preference', '')} {str(getattr(rdata, 'exchange', '')).rstrip('.')}".strip()
        if rtype == "TXT":
            strings = getattr(rdata, "strings", None)
            if strings is not None:
                return "".join(
                    s.decode("utf-8", "replace") if isinstance(s, (bytes, bytearray)) else str(s)
                    for s in strings
                )
        return str(rdata).rstrip(".")
    except Exception as exc:  # noqa: BLE001
        logger.debug("parse_dns_answer(%s) failed: %s", rtype, exc)
        return ""


# ---------------------------------------------------------------------------
# SSL certificate (stdlib ssl + socket)
# ---------------------------------------------------------------------------
def ssl_cert(domain: str, port: int = 443) -> dict:
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((domain, port), timeout=_timeout()) as sock:
            with ctx.wrap_socket(sock, server_hostname=domain) as ssock:
                cert = ssock.getpeercert()
                cipher = ssock.cipher()
                version = ssock.version()
    except Exception as exc:  # noqa: BLE001 - connect / tls / cert errors
        logger.info("ssl_cert failed for %s:%s: %s", domain, port, exc)
        return {"status": "unavailable", "reason": f"ssl error: {exc}"}

    if not cert:
        return {"status": "unavailable", "reason": "no certificate returned"}

    parsed = parse_ssl_cert(cert)
    parsed["cipher"] = cipher[0] if cipher else None
    parsed["tls_version"] = version
    return parsed


def parse_ssl_cert(cert: dict) -> dict:
    """Convert the stdlib ``getpeercert()`` dict into a flat enrichment dict."""
    if not isinstance(cert, dict):
        return {"status": "unavailable", "reason": "cert not a dict"}

    def _flatten_name(seq):
        out = {}
        for rdn in seq or []:
            for key, val in rdn:
                out[key] = val
        return out

    subject = _flatten_name(cert.get("subject"))
    issuer = _flatten_name(cert.get("issuer"))

    san = [v for (t, v) in (cert.get("subjectAltName") or []) if t == "DNS"]

    not_before = cert.get("notBefore")
    not_after = cert.get("notAfter")
    days_remaining = None
    if not_after:
        try:
            exp = datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
            days_remaining = (exp - datetime.now(timezone.utc)).days
        except ValueError:
            days_remaining = None

    return {
        "status": "ok",
        "subject_cn": subject.get("commonName"),
        "issuer_cn": issuer.get("commonName"),
        "issuer_org": issuer.get("organizationName"),
        "serial_number": cert.get("serialNumber"),
        "not_before": not_before,
        "not_after": not_after,
        "days_remaining": days_remaining,
        "san": sorted(set(san)),
    }


# ---------------------------------------------------------------------------
# Combined
# ---------------------------------------------------------------------------
def enrich_domain(value: str) -> dict:
    """Run all four domain signals and combine them into one enrichment dict."""
    domain = normalize_domain(value)
    if not domain:
        record(_PROVIDER, "fallback", "could not parse domain")
        return {"status": "unavailable", "reason": "could not parse domain", "kind": "domain"}

    sources = {
        "whois": whois_lookup(domain),
        "rdap": rdap_lookup(domain),
        "dns": dns_lookup(domain),
        "ssl": ssl_cert(domain),
    }
    ok = any(s.get("status") == "ok" for s in sources.values())

    if ok:
        real_srcs = [k for k, v in sources.items() if v.get("status") == "ok"]
        record(_PROVIDER, "real", f"{domain}: {','.join(real_srcs)}")
        status = "ok"
    else:
        record(_PROVIDER, "fallback", f"{domain}: no source reachable")
        status = "unavailable"

    return {
        "kind": "domain",
        "domain": domain,
        "status": status,
        "sources": sources,
    }

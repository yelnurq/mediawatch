"""Crypto wallet enrichment across BTC, ETH and TRON.

All lookups go through real public block explorers over httpx with a timeout:

  * BTC  — Blockchair (default) or Blockchain.com (fallback host), no key.
  * ETH  — Etherscan, *gated* on ``ETHERSCAN_API_KEY``; disabled without it.
  * TRON — Tronscan public API, no key.

Each function returns ``{"status": "ok", ...}`` with balance, transaction count,
first-seen timestamp and any address labels — or ``{"status": "unavailable",
...}`` on any error / missing credential. Never fabricates balances.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from app.capabilities import env, record

logger = logging.getLogger("amw.enrichment.crypto")

_PROVIDER = "enrich-crypto"

_BTC_RE = re.compile(r"^(bc1[0-9a-z]{6,87}|[13][a-km-zA-HJ-NP-Z1-9]{25,39})$")
_ETH_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_TRON_RE = re.compile(r"^T[1-9A-HJ-NP-Za-km-z]{33}$")


def _timeout() -> float:
    try:
        return float(env("ENRICH_TIMEOUT", "12"))
    except ValueError:
        return 12.0


def detect_chain(address: str) -> str:
    a = (address or "").strip()
    if _ETH_RE.match(a):
        return "ethereum"
    if _TRON_RE.match(a):
        return "tron"
    if _BTC_RE.match(a):
        return "bitcoin"
    return "unknown"


def _httpx():
    try:
        import httpx  # type: ignore

        return httpx
    except ImportError:  # pragma: no cover - httpx is a base dep
        return None


def _iso_from_epoch(seconds) -> str | None:
    try:
        return datetime.fromtimestamp(int(seconds), tz=timezone.utc).isoformat()
    except (ValueError, TypeError, OSError, OverflowError):
        return None


# ---------------------------------------------------------------------------
# Bitcoin — Blockchair, then Blockchain.com
# ---------------------------------------------------------------------------
def enrich_btc(address: str) -> dict:
    httpx = _httpx()
    if httpx is None:
        return {"status": "unavailable", "reason": "httpx missing", "chain": "bitcoin"}

    # Blockchair dashboard endpoint (no key needed for low volume).
    base = env("BLOCKCHAIR_BASE", "https://api.blockchair.com").rstrip("/")
    url = f"{base}/bitcoin/dashboards/address/{address}"
    try:
        resp = httpx.get(url, timeout=_timeout(), follow_redirects=True)
        if resp.status_code < 400:
            data = (resp.json() or {}).get("data", {}).get(address, {})
            addr = data.get("address") or {}
            if addr:
                return {
                    "status": "ok",
                    "chain": "bitcoin",
                    "source": "blockchair",
                    "balance": addr.get("balance", 0) / 1e8,
                    "balance_unit": "BTC",
                    "tx_count": addr.get("transaction_count", 0),
                    "received": addr.get("received", 0) / 1e8,
                    "spent": addr.get("spent", 0) / 1e8,
                    "first_seen": addr.get("first_seen_receiving"),
                    "last_seen": addr.get("last_seen_spending") or addr.get("last_seen_receiving"),
                    "labels": [],
                }
    except Exception as exc:  # noqa: BLE001
        logger.info("blockchair btc lookup failed for %s: %s", address, exc)

    # Fallback host: Blockchain.com
    bc_base = env("BLOCKCHAIN_COM_BASE", "https://blockchain.info").rstrip("/")
    try:
        resp = httpx.get(f"{bc_base}/rawaddr/{address}?limit=0", timeout=_timeout(), follow_redirects=True)
        if resp.status_code >= 400:
            return {"status": "unavailable", "reason": f"http {resp.status_code}", "chain": "bitcoin"}
        data = resp.json() or {}
        txs = data.get("txs") or []
        first_seen = _iso_from_epoch(txs[-1].get("time")) if txs else None
        return {
            "status": "ok",
            "chain": "bitcoin",
            "source": "blockchain.com",
            "balance": data.get("final_balance", 0) / 1e8,
            "balance_unit": "BTC",
            "tx_count": data.get("n_tx", 0),
            "received": data.get("total_received", 0) / 1e8,
            "spent": data.get("total_sent", 0) / 1e8,
            "first_seen": first_seen,
            "last_seen": None,
            "labels": [],
        }
    except Exception as exc:  # noqa: BLE001
        logger.info("blockchain.com btc lookup failed for %s: %s", address, exc)
        return {"status": "unavailable", "reason": f"btc error: {exc}", "chain": "bitcoin"}


# ---------------------------------------------------------------------------
# Ethereum — Etherscan (gated on ETHERSCAN_API_KEY)
# ---------------------------------------------------------------------------
def enrich_eth(address: str) -> dict:
    key = env("ETHERSCAN_API_KEY")
    if not key:
        record(_PROVIDER, "disabled", "ETHERSCAN_API_KEY missing")
        return {"status": "unavailable", "reason": "ETHERSCAN_API_KEY not set", "chain": "ethereum"}

    httpx = _httpx()
    if httpx is None:
        return {"status": "unavailable", "reason": "httpx missing", "chain": "ethereum"}

    base = env("ETHERSCAN_BASE", "https://api.etherscan.io/api").rstrip("/")
    try:
        bal_resp = httpx.get(
            base,
            params={"module": "account", "action": "balance", "address": address,
                    "tag": "latest", "apikey": key},
            timeout=_timeout(),
            follow_redirects=True,
        )
        if bal_resp.status_code >= 400:
            return {"status": "unavailable", "reason": f"http {bal_resp.status_code}", "chain": "ethereum"}
        bal_json = bal_resp.json() or {}
        if str(bal_json.get("status")) != "1" and "result" not in bal_json:
            return {"status": "unavailable", "reason": bal_json.get("message", "etherscan error"),
                    "chain": "ethereum"}
        wei = int(bal_json.get("result", 0) or 0)
    except Exception as exc:  # noqa: BLE001
        logger.info("etherscan balance failed for %s: %s", address, exc)
        return {"status": "unavailable", "reason": f"eth error: {exc}", "chain": "ethereum"}

    tx_count = 0
    first_seen = None
    try:
        tx_resp = httpx.get(
            base,
            params={"module": "account", "action": "txlist", "address": address,
                    "startblock": 0, "endblock": 99999999, "page": 1, "offset": 1,
                    "sort": "asc", "apikey": key},
            timeout=_timeout(),
            follow_redirects=True,
        )
        tx_json = tx_resp.json() or {}
        results = tx_json.get("result")
        if isinstance(results, list) and results:
            first_seen = _iso_from_epoch(results[0].get("timeStamp"))
        # proxy nonce gives an exact outgoing tx count
        nonce_resp = httpx.get(
            base,
            params={"module": "proxy", "action": "eth_getTransactionCount",
                    "address": address, "tag": "latest", "apikey": key},
            timeout=_timeout(),
            follow_redirects=True,
        )
        nj = nonce_resp.json() or {}
        if isinstance(nj.get("result"), str) and nj["result"].startswith("0x"):
            tx_count = int(nj["result"], 16)
    except Exception as exc:  # noqa: BLE001
        logger.info("etherscan tx lookup failed for %s: %s", address, exc)

    record(_PROVIDER, "real", f"etherscan {address[:10]}")
    return {
        "status": "ok",
        "chain": "ethereum",
        "source": "etherscan",
        "balance": wei / 1e18,
        "balance_unit": "ETH",
        "tx_count": tx_count,
        "first_seen": first_seen,
        "labels": [],
    }


# ---------------------------------------------------------------------------
# TRON — Tronscan public API
# ---------------------------------------------------------------------------
def enrich_tron(address: str) -> dict:
    httpx = _httpx()
    if httpx is None:
        return {"status": "unavailable", "reason": "httpx missing", "chain": "tron"}

    base = env("TRONSCAN_BASE", "https://apilist.tronscanapi.com").rstrip("/")
    try:
        resp = httpx.get(
            f"{base}/api/accountv2",
            params={"address": address},
            timeout=_timeout(),
            follow_redirects=True,
        )
    except Exception as exc:  # noqa: BLE001
        logger.info("tronscan lookup failed for %s: %s", address, exc)
        return {"status": "unavailable", "reason": f"tron error: {exc}", "chain": "tron"}

    if resp.status_code >= 400:
        return {"status": "unavailable", "reason": f"http {resp.status_code}", "chain": "tron"}

    try:
        data = resp.json() or {}
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "reason": f"parse error: {exc}", "chain": "tron"}

    if not data or not data.get("address"):
        return {"status": "unavailable", "reason": "address not found", "chain": "tron"}

    labels = []
    tag = data.get("addressTag") or data.get("publicTag")
    if tag:
        labels.append(str(tag))

    return {
        "status": "ok",
        "chain": "tron",
        "source": "tronscan",
        "balance": (data.get("balance", 0) or 0) / 1e6,
        "balance_unit": "TRX",
        "tx_count": data.get("totalTransactionCount", 0),
        "first_seen": _iso_from_epoch((data.get("date_created") or 0) / 1000)
        if data.get("date_created") else None,
        "labels": labels,
    }


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------
def enrich_wallet(value: str) -> dict:
    address = (value or "").strip()
    chain = detect_chain(address)
    if chain == "bitcoin":
        result = enrich_btc(address)
    elif chain == "ethereum":
        result = enrich_eth(address)
    elif chain == "tron":
        result = enrich_tron(address)
    else:
        record(_PROVIDER, "fallback", "unrecognized address format")
        return {"status": "unavailable", "reason": "unrecognized address format",
                "kind": "wallet", "address": address}

    if result.get("status") == "ok":
        record(_PROVIDER, "real", f"{chain} {address[:10]}")

    result["kind"] = "wallet"
    result["address"] = address
    return result

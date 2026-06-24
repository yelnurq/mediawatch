"""
FraudVision AI — Batch Real KZ Fraud Data Seeder
=================================================
Reads all URLs from tmp/instagram_reels.txt and tmp/youtube_shorts.txt,
ingests each through the /api/media/ingest-url pipeline, and saves results.

Usage:
    python tmp/seed_real_data.py
    python tmp/seed_real_data.py --base-url http://10.0.1.34:8001 --delay 5

Output: tmp/seed_results.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

try:
    import requests
except ImportError:
    print("ERROR: 'requests' not installed. Run: pip install requests")
    sys.exit(1)

# ── Config ────────────────────────────────────────────────────────────────────
DEFAULT_BASE = "http://localhost:8001"
ADMIN_EMAIL = "system@local"
ADMIN_PASSWORD = "password"
DEFAULT_DELAY = 3   # seconds between requests (be polite to yt-dlp)

ROOT = Path(__file__).parent.parent
YOUTUBE_FILE = ROOT / "tmp" / "youtube_shorts.txt"
INSTAGRAM_FILE = ROOT / "tmp" / "instagram_reels.txt"
RESULTS_FILE = ROOT / "tmp" / "seed_results.json"


def load_urls(path: Path) -> list[str]:
    if not path.exists():
        print(f"  WARNING: {path} not found — skipping")
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    urls = [l.strip() for l in lines if l.strip() and not l.startswith("#")]
    return urls


def detect_platform(url: str) -> str:
    u = url.lower()
    if "youtube.com" in u or "youtu.be" in u:
        return "YouTube"
    if "tiktok.com" in u:
        return "TikTok"
    if "instagram.com" in u:
        return "Instagram"
    return "URL"


def login(api: str) -> dict:
    """Log in and return auth headers dict. Falls back to no-auth if auth disabled."""
    try:
        r = requests.post(
            f"{api}/auth/login",
            json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
            timeout=10,
        )
        data = r.json()
        if data.get("access_token"):
            return {"Authorization": f"Bearer {data['access_token']}"}
        # Auth disabled → open access
        return {}
    except Exception as exc:
        print(f"  WARNING: login failed ({exc}) — proceeding without auth")
        return {}


def ingest_url(api: str, url: str, headers: dict) -> dict:
    """POST one URL to the pipeline. Returns result dict."""
    platform = detect_platform(url)
    try:
        r = requests.post(
            f"{api}/media/ingest-url",
            json={"url": url, "platform": platform},
            headers=headers,
            timeout=120,   # yt-dlp + Whisper can take up to 2min
        )
        data = r.json()
        if r.status_code in (200, 201):
            return {
                "url": url,
                "platform": platform,
                "status": "ok",
                "case_id": data.get("case_id") or data.get("id"),
                "risk_score": data.get("risk_score", data.get("risk")),
                "category": data.get("category"),
                "http_status": r.status_code,
            }
        else:
            return {
                "url": url,
                "platform": platform,
                "status": "error",
                "http_status": r.status_code,
                "error": json.dumps(data)[:200],
            }
    except requests.exceptions.Timeout:
        return {"url": url, "platform": platform, "status": "timeout",
                "error": "request timed out after 120s"}
    except Exception as exc:
        return {"url": url, "platform": platform, "status": "error",
                "error": str(exc)[:200]}


def main(base: str, delay: int, dry_run: bool = False) -> None:
    base = base.rstrip("/")
    api = f"{base}/api"

    # Load all URLs
    yt_urls = load_urls(YOUTUBE_FILE)
    ig_urls = load_urls(INSTAGRAM_FILE)
    all_urls = yt_urls + ig_urls

    print(f"FraudVision AI — Batch Seeder")
    print(f"  YouTube shorts : {len(yt_urls)}")
    print(f"  Instagram reels: {len(ig_urls)}")
    print(f"  Total URLs     : {len(all_urls)}")
    print(f"  Backend        : {base}")
    print(f"  Delay          : {delay}s between requests")
    if dry_run:
        print(f"  Mode           : DRY RUN (no actual requests)")
    print()

    if not all_urls:
        print("ERROR: No URLs found. Check tmp/youtube_shorts.txt and tmp/instagram_reels.txt")
        sys.exit(1)

    if dry_run:
        for i, url in enumerate(all_urls, 1):
            plat = detect_platform(url)
            print(f"  [{i:02d}/{len(all_urls):02d}] {plat:10s} {url}")
        return

    # Auth
    print("Authenticating...")
    headers = login(api)
    auth_mode = "with JWT" if headers else "open (no auth)"
    print(f"  Auth mode: {auth_mode}\n")

    results: list[dict] = []
    failed = 0
    start_all = time.time()

    for i, url in enumerate(all_urls, 1):
        plat = detect_platform(url)
        print(f"Ingesting [{i:02d}/{len(all_urls):02d}] {plat:10s} {url}")
        t0 = time.time()

        result = ingest_url(api, url, headers)
        elapsed = round(time.time() - t0, 1)

        if result["status"] == "ok":
            case_id = result.get("case_id") or "queued"
            risk = result.get("risk_score", "?")
            category = result.get("category", "?")
            print(f"  ✅  case_id: {case_id}  risk: {risk}  category: {category}  ({elapsed}s)")
        elif result["status"] == "timeout":
            failed += 1
            print(f"  ⏳  TIMEOUT after {elapsed}s — pipeline still running (case may appear later)")
        else:
            failed += 1
            print(f"  ❌  ERROR [{result.get('http_status', '?')}]: {result.get('error', '')[:100]}")

        results.append(result)

        # Save incrementally so progress is not lost on interrupt
        RESULTS_FILE.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

        if i < len(all_urls):
            time.sleep(delay)

    # Final summary
    elapsed_total = round(time.time() - start_all)
    ok_count = len([r for r in results if r["status"] == "ok"])
    print(f"\n{'='*60}")
    print(f"BATCH COMPLETE")
    print(f"  Total  : {len(all_urls)}")
    print(f"  OK     : {ok_count}")
    print(f"  Failed : {failed}")
    print(f"  Elapsed: {elapsed_total}s")
    print(f"  Results: {RESULTS_FILE}")
    print('='*60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Batch ingest KZ fraud URLs")
    parser.add_argument("--base-url", default=DEFAULT_BASE)
    parser.add_argument("--delay", type=int, default=DEFAULT_DELAY,
                        help="Seconds to wait between requests (default: 3)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print URLs without sending requests")
    args = parser.parse_args()
    main(args.base_url, args.delay, args.dry_run)

"""Скачивание медиафайла собранного видео по URL (yt-dlp), чтобы прогнать его
через тот же видео-конвейер, что и загруженные файлы. Ключи НЕ требуются для
публичных видео; площадки могут ограничивать дата-центровые IP — деградирует
gracefully (возвращает None), НИКОГДА не бросает.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import tempfile

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.media_fetch")
_PROVIDER = "media_fetch"

# Плейсхолдер-URL ручного ввода/загрузки — для них скачивать нечего.
_SKIP_PREFIXES = ("https://manual/", "https://upload/")


def available() -> bool:
    import shutil

    return has_module("yt_dlp") and bool(shutil.which("ffmpeg"))


def mode() -> str:
    m = "real" if available() else "fallback"
    record(_PROVIDER, m, "yt-dlp + ffmpeg" if m == "real" else "yt-dlp/ffmpeg недоступны")
    return m


def is_fetchable(url: str) -> bool:
    u = (url or "").strip().lower()
    return u.startswith(("http://", "https://")) and not u.startswith(_SKIP_PREFIXES)


def download(url: str, max_seconds: int = 600, max_mb: int = 60, timeout: int = 180) -> bytes | None:
    """Скачать видео по URL (<=480p). Возвращает байты или None.

    Пробует через SCRAPER_PROXY (если задан), затем НАПРЯМУЮ: некоторые площадки
    (напр. YouTube) отдают 403 через резидентный прокси, но качаются напрямую с
    этого IP; TikTok/IG наоборот требуют прокси. Никогда не бросает."""
    if not is_fetchable(url) or not has_module("yt_dlp"):
        return None
    proxy = env("SCRAPER_PROXY", "") or env("PLAYWRIGHT_PROXY", "")
    for pxy in ([proxy, ""] if proxy else [""]):
        data = _run_ytdlp(url, max_mb, timeout, pxy)
        if data is not None:
            return data
    return None


def _run_ytdlp(url: str, max_mb: int, timeout: int, proxy: str) -> bytes | None:
    """Один прогон yt-dlp (с прокси или без). Возвращает байты или None."""
    tmpdir = tempfile.mkdtemp(prefix="amw_fetch_")
    out_tmpl = os.path.join(tmpdir, "media.%(ext)s")
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "-f", "best[height<=480][ext=mp4]/best[height<=480]/best/bestvideo+bestaudio",
        "--no-playlist", "--no-warnings", "--quiet",
        "--max-filesize", f"{max_mb}M",
        "--socket-timeout", "30",
        "-o", out_tmpl,
        url,
    ]
    if proxy:
        # after "yt_dlp" (index 3); Bright Data intercepts HTTPS → skip cert check here only
        cmd[3:3] = ["--proxy", proxy, "--no-check-certificate"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
        if proc.returncode != 0:
            logger.info("yt-dlp rc=%s (proxy=%s): %s", proc.returncode, bool(proxy),
                        (proc.stderr or b"")[:160])
        files = [os.path.join(tmpdir, f) for f in os.listdir(tmpdir)] if os.path.isdir(tmpdir) else []
        files = [f for f in files if os.path.isfile(f) and os.path.getsize(f) > 0]
        if not files:
            return None
        path = max(files, key=os.path.getsize)
        if os.path.getsize(path) > max_mb * 1024 * 1024 * 1.2:
            return None
        with open(path, "rb") as fh:
            data = fh.read()
        record(_PROVIDER, "real", "downloaded" + (" (direct)" if not proxy else " (proxy)"))
        return data
    except subprocess.TimeoutExpired:
        logger.info("yt-dlp timeout for %s", url[:80])
        return None
    except Exception as exc:  # noqa: BLE001
        logger.warning("media download failed: %s", exc)
        return None
    finally:
        try:
            import shutil

            shutil.rmtree(tmpdir, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass

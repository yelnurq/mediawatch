"""Capability detection & provider registry.

Production providers (real ASR, OCR, detection, collectors, LLM, enrichment …)
are *optional*: they activate when their dependency — a Python package, a model
file, a GPU, or an API key — is present, and otherwise the platform gracefully
falls back to the deterministic heuristic implementation that shipped with the
MVP. This module is the single source of truth for "what is running for real".

Nothing here imports a heavy dependency at module load — detection is done via
``importlib.util.find_spec`` so the base image stays lean and always boots.
"""
from __future__ import annotations

import importlib.util
import logging
import os
import threading

# Try to load .env manually into os.environ if not already present,
# since Pydantic BaseSettings reads it but does not populate os.environ,
# and capabilities/providers rely on os.getenv().
try:
    from pathlib import Path
    for path in (Path(".env"), Path("backend/.env"), Path("../.env"), Path(__file__).parent.parent / ".env"):
        if path.is_file():
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if "=" in line:
                        k, v = line.split("=", 1)
                        k = k.strip()
                        v = v.strip().strip("'\"")
                        if k and k not in os.environ:
                            os.environ[k] = v
            break
except Exception:
    pass

logger = logging.getLogger("amw.capabilities")

_lock = threading.Lock()
# provider name -> {"mode": "real"|"fallback"|"disabled", "detail": str}
_registry: dict[str, dict] = {}


def has_module(*names: str) -> bool:
    """True only if every named importable package is installed."""
    for n in names:
        try:
            if importlib.util.find_spec(n) is None:
                return False
        except (ImportError, ValueError, ModuleNotFoundError):
            return False
    return True


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default) or default


def record(provider: str, mode: str, detail: str = "") -> None:
    """Register the active mode of a provider (called once at first use)."""
    with _lock:
        _registry[provider] = {"mode": mode, "detail": detail}
    if mode == "real":
        logger.info("provider %s → REAL (%s)", provider, detail)
    else:
        logger.info("provider %s → %s (%s)", provider, mode, detail)


def report() -> dict:
    """Snapshot of every provider's mode — surfaced at /api/system/capabilities."""
    with _lock:
        return {
            "providers": dict(_registry),
            "summary": {
                "real": sum(1 for v in _registry.values() if v["mode"] == "real"),
                "fallback": sum(1 for v in _registry.values() if v["mode"] == "fallback"),
                "disabled": sum(1 for v in _registry.values() if v["mode"] == "disabled"),
                "total": len(_registry),
            },
        }

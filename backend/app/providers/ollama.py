"""Ollama local-model provider — optional PRIMARY inference when OLLAMA_BASE_URL is set.

When the operator runs Ollama (e.g. a local RTX laptop exposed via ngrok) and sets
``OLLAMA_BASE_URL``, heavy inference is routed there first and OpenAI becomes the automatic
fallback. Wiring lives in the existing providers:

    vision.analyze_image()   → _analyze_ollama()   (OLLAMA_MODEL_VISION, default llava:13b)
    openai_llm.assess()      → _assess_ollama()    (OLLAMA_MODEL_TEXT,   default mistral)
    asr.transcribe()         → _transcribe_ollama() (only if a whisper-capable tag exists)

This module is the low-level client only: HTTP (bounded timeouts, never raises), a cached
reachability probe so per-call latency stays low, and lenient JSON parsing. Every public
helper degrades to None/[]/False on any error so the caller falls back to OpenAI.

Ollama hosts text + vision models but has NO speech-to-text model by default, so ASR only
uses it when an explicitly whisper-tagged model is present (otherwise the OpenAI Whisper API
stays the real ASR path).
"""
from __future__ import annotations

import base64
import json
import logging
import time

from app.capabilities import env, record

logger = logging.getLogger("amw.ollama")
_PROVIDER = "ai.ollama"

# Cached reachability probe — avoid a network round-trip on every single inference call.
_probe: dict = {"ts": 0.0, "ok": False, "models": []}
_PROBE_TTL = 30.0


def base_url() -> str:
    return (env("OLLAMA_BASE_URL", "") or "").rstrip("/")


def model_text() -> str:
    return env("OLLAMA_MODEL_TEXT", "mistral")


def model_vision() -> str:
    return env("OLLAMA_MODEL_VISION", "llava:13b")


def configured() -> bool:
    return bool(base_url())


def _headers() -> dict:
    # A non-default User-Agent (and the explicit skip header) bypasses the ngrok free-tier
    # browser interstitial that would otherwise wrap /api/* responses in HTML.
    return {"User-Agent": "amw-server/1.0", "ngrok-skip-browser-warning": "1"}


def tags(timeout: float = 2.0) -> list[str]:
    """Return available model names from /api/tags, or [] on any error/unreachable."""
    if not configured():
        return []
    try:
        import httpx

        r = httpx.get(f"{base_url()}/api/tags", headers=_headers(), timeout=timeout)
        r.raise_for_status()
        models = r.json().get("models", []) or []
        return [m.get("name", "") for m in models if m.get("name")]
    except Exception as exc:  # noqa: BLE001
        logger.info("ollama /api/tags unreachable: %s", str(exc)[:160])
        return []


def reachable(force: bool = False) -> bool:
    """Cached reachability check (30s TTL). Used as the gate before every Ollama call."""
    if not configured():
        return False
    now = time.time()
    if force or (now - _probe["ts"]) > _PROBE_TTL:
        names = tags()
        _probe.update(ts=now, ok=bool(names), models=names)
    return bool(_probe["ok"])


def available_models(force: bool = False) -> list[str]:
    reachable(force=force)
    return list(_probe["models"])


def has_whisper_model() -> bool:
    """True only if a whisper-capable tag is actually present (Ollama has none by default)."""
    if not configured():
        return False
    want = (env("OLLAMA_WHISPER_MODEL", "") or "").strip()
    names = available_models()
    if want:
        return any(n == want or n.split(":")[0] == want.split(":")[0] for n in names)
    return any("whisper" in n.lower() for n in names)


def generate(
    model: str,
    prompt: str,
    *,
    system: str | None = None,
    images: list[bytes] | None = None,
    fmt: str | None = "json",
    timeout: float = 60.0,
    options: dict | None = None,
) -> str | None:
    """POST /api/generate (non-streaming). Returns the raw 'response' text, or None on error.

    ``images`` are raw bytes (base64-encoded here) for vision models like llava.
    ``fmt='json'`` asks Ollama to constrain output to valid JSON.
    """
    if not configured():
        return None
    payload: dict = {"model": model, "prompt": prompt, "stream": False}
    if system:
        payload["system"] = system
    if fmt:
        payload["format"] = fmt
    if images:
        payload["images"] = [base64.b64encode(b).decode() for b in images]
    if options:
        payload["options"] = options
    try:
        import httpx

        r = httpx.post(
            f"{base_url()}/api/generate", json=payload, headers=_headers(), timeout=timeout
        )
        r.raise_for_status()
        text = r.json().get("response", "") or ""
        record(_PROVIDER, "real", f"model={model}")
        return text
    except Exception as exc:  # noqa: BLE001
        logger.warning("ollama generate(model=%s) failed: %s", model, str(exc)[:160])
        return None


def loads_json(text: str) -> dict | None:
    """Lenient JSON parse (strip ```json fences / outermost braces). None on failure.

    Local models are less strict than gpt-4o at emitting bare JSON even with format='json'.
    """
    s = (text or "").strip()
    if not s:
        return None
    if s.startswith("```"):
        s = s.strip("`")
        if s[:4].lower() == "json":
            s = s[4:]
        s = s.strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        a, b = s.find("{"), s.rfind("}")
        if a != -1 and b > a:
            try:
                return json.loads(s[a : b + 1])
            except json.JSONDecodeError:
                return None
        return None


def status() -> dict:
    """Health snapshot for GET /api/system/ollama-status. Never leaks the URL value."""
    ok = reachable(force=True)
    return {
        "ollama_available": ok,
        "ollama_url": "set" if configured() else "not configured",
        "models_available": available_models() if ok else [],
        "model_text": model_text() if configured() else None,
        "model_vision": model_vision() if configured() else None,
        "mode": "ollama+openai" if ok else "openai-only",
    }

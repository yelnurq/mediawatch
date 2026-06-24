"""Thin Anthropic Claude client wrapper.

This is the single, lazy, never-crashing gateway to the Anthropic Messages API
used by the investigative copilot (and optionally by the NER provider). It is
*real* only when both the ``anthropic`` package and an ``ANTHROPIC_API_KEY`` are
present; otherwise it records a ``fallback``/``disabled`` capability and returns
a structured no-op so callers can degrade gracefully.

Nothing heavy is imported at module load: the ``anthropic`` SDK is imported
lazily inside :func:`_client`, wrapped in ``try/except ImportError``. The module
never raises at import time and never crashes the app.

Public surface
--------------
``complete(system, messages, tools=None, ...)`` -> dict
    Run one round-trip against the Messages API. Returns a normalized dict::

        {
          "ok": bool,
          "mode": "real" | "fallback" | "disabled",
          "stop_reason": str | "",
          "text": str,                 # concatenated text blocks
          "tool_calls": [ {"id", "name", "input"} ],
          "content": [ raw content blocks as dicts ],   # for echoing back
          "reason": str,               # populated when ok is False
          "usage": {"input_tokens", "output_tokens"} | {},
        }

``mode()`` -> "real" | "fallback" | "disabled"
``is_real()`` -> bool
``model_name()`` -> str
``extract_entities(text)`` -> list[dict]   # best-effort NER via Claude
"""
from __future__ import annotations

import json
import logging

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.providers.llm")

_PROVIDER = "copilot-llm"

# Cache the constructed Anthropic client (or the sentinel ``False`` meaning
# "tried and unavailable").
_CLIENT = None  # type: ignore[var-annotated]

_DEFAULT_MODEL = "claude-sonnet-4-6"


# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------
def model_name() -> str:
    """The configured Claude model id (``COPILOT_MODEL``)."""
    return env("COPILOT_MODEL", _DEFAULT_MODEL) or _DEFAULT_MODEL


def _api_key() -> str:
    return env("ANTHROPIC_API_KEY")


def mode() -> str:
    """Real only when the dependency *and* the credential are both present."""
    if not has_module("anthropic"):
        return "disabled"
    if not _api_key():
        return "fallback"
    return "real"


def is_real() -> bool:
    return mode() == "real"


# ---------------------------------------------------------------------------
# Lazy client construction
# ---------------------------------------------------------------------------
def _client():
    """Construct & cache the Anthropic client, or return ``False``.

    Never raises: a missing package, a missing key, or a constructor error all
    degrade to ``False`` with a recorded capability.
    """
    global _CLIENT
    if _CLIENT is not None:
        return _CLIENT

    if not has_module("anthropic"):
        record(_PROVIDER, "disabled", "anthropic package not installed")
        _CLIENT = False
        return False

    key = _api_key()
    if not key:
        record(_PROVIDER, "fallback", "ANTHROPIC_API_KEY not configured")
        _CLIENT = False
        return False

    try:
        import anthropic  # type: ignore
    except ImportError as exc:  # pragma: no cover - guarded by has_module
        record(_PROVIDER, "disabled", f"anthropic import failed: {exc}")
        _CLIENT = False
        return False

    try:
        _CLIENT = anthropic.Anthropic(api_key=key)
    except Exception as exc:  # noqa: BLE001 - never crash on bad config
        logger.warning("anthropic client construction failed: %s", exc)
        record(_PROVIDER, "disabled", f"client init failed: {exc}")
        _CLIENT = False
        return False

    record(_PROVIDER, "real", f"anthropic client ready ({model_name()})")
    return _CLIENT


def reset_client() -> None:
    """Drop the cached client (used by tests after monkeypatching)."""
    global _CLIENT
    _CLIENT = None


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------
def _block_to_dict(block) -> dict:
    """Convert an SDK content block (object or dict) to a plain dict."""
    if isinstance(block, dict):
        return block
    btype = getattr(block, "type", None)
    if btype == "text":
        return {"type": "text", "text": getattr(block, "text", "")}
    if btype == "tool_use":
        return {
            "type": "tool_use",
            "id": getattr(block, "id", ""),
            "name": getattr(block, "name", ""),
            "input": getattr(block, "input", {}) or {},
        }
    if btype == "thinking":
        return {
            "type": "thinking",
            "thinking": getattr(block, "thinking", ""),
            "signature": getattr(block, "signature", ""),
        }
    # Unknown block — best-effort passthrough.
    out = {"type": btype or "unknown"}
    for attr in ("text", "id", "name", "input"):
        val = getattr(block, attr, None)
        if val is not None:
            out[attr] = val
    return out


def _normalize_response(resp) -> dict:
    """Turn an SDK ``Message`` into the normalized dict described in the docstring."""
    content_blocks = getattr(resp, "content", None) or []
    blocks = [_block_to_dict(b) for b in content_blocks]

    text_parts: list[str] = []
    tool_calls: list[dict] = []
    for b in blocks:
        if b.get("type") == "text":
            text_parts.append(b.get("text", ""))
        elif b.get("type") == "tool_use":
            tool_calls.append(
                {
                    "id": b.get("id", ""),
                    "name": b.get("name", ""),
                    "input": b.get("input", {}) or {},
                }
            )

    usage_obj = getattr(resp, "usage", None)
    usage = {}
    if usage_obj is not None:
        usage = {
            "input_tokens": getattr(usage_obj, "input_tokens", 0),
            "output_tokens": getattr(usage_obj, "output_tokens", 0),
        }

    return {
        "ok": True,
        "mode": "real",
        "stop_reason": getattr(resp, "stop_reason", "") or "",
        "text": "".join(text_parts).strip(),
        "tool_calls": tool_calls,
        "content": blocks,
        "reason": "",
        "usage": usage,
    }


def _disabled_result(reason: str, mode_: str) -> dict:
    return {
        "ok": False,
        "mode": mode_,
        "stop_reason": "",
        "text": "",
        "tool_calls": [],
        "content": [],
        "reason": reason,
        "usage": {},
    }


# ---------------------------------------------------------------------------
# Public: complete
# ---------------------------------------------------------------------------
def complete(
    system: str,
    messages: list[dict],
    tools: list[dict] | None = None,
    *,
    max_tokens: int | None = None,
    tool_choice: dict | None = None,
) -> dict:
    """Run one Messages API round-trip.

    Parameters
    ----------
    system:
        The system prompt (string).
    messages:
        A list of ``{"role", "content"}`` dicts, where ``content`` is either a
        string or a list of content blocks (the standard Anthropic shape). The
        caller owns the multi-turn tool-use loop and passes the full history.
    tools:
        Optional list of tool definitions (``{"name", "description",
        "input_schema"}``).
    max_tokens:
        Output cap (defaults to ``COPILOT_MAX_TOKENS`` or 1500).
    tool_choice:
        Optional ``tool_choice`` directive.

    Returns the normalized dict. On any error (missing dep/key, network, API)
    returns ``ok=False`` with a ``reason`` and never raises.
    """
    client = _client()
    if not client:
        return _disabled_result(
            "anthropic unavailable (missing package or ANTHROPIC_API_KEY)",
            mode(),
        )

    if max_tokens is None:
        try:
            max_tokens = int(env("COPILOT_MAX_TOKENS", "1500") or "1500")
        except ValueError:
            max_tokens = 1500

    kwargs: dict = {
        "model": model_name(),
        "max_tokens": max_tokens,
        "system": system or "",
        "messages": messages,
    }
    if tools:
        kwargs["tools"] = tools
    if tool_choice:
        kwargs["tool_choice"] = tool_choice

    try:
        resp = client.messages.create(**kwargs)
    except Exception as exc:  # noqa: BLE001 - API/network errors are non-fatal
        logger.warning("anthropic messages.create failed: %s", exc)
        record(_PROVIDER, "fallback", f"messages.create error: {exc}")
        return _disabled_result(f"anthropic API error: {exc}", "fallback")

    try:
        return _normalize_response(resp)
    except Exception as exc:  # noqa: BLE001 - never crash on a weird response
        logger.warning("anthropic response normalization failed: %s", exc)
        return _disabled_result(f"response parse error: {exc}", "fallback")


# ---------------------------------------------------------------------------
# Public: extract_entities (best-effort NER, used by app.providers.ner)
# ---------------------------------------------------------------------------
_ENTITY_SYSTEM = (
    "You are an information-extraction engine for a fraud-investigation "
    "platform. Extract structured entities from the provided text. Return ONLY "
    "a JSON array (no prose, no markdown fences) of objects with keys 'type' "
    "and 'value'. Allowed types: person, org, gpe, wallet, iban, bank_card, "
    "phone, email, telegram, domain, social_handle. If none are present, "
    "return []."
)


def extract_entities(text: str) -> list[dict]:
    """Best-effort entity extraction via Claude. Returns [] on any failure."""
    if not text or not isinstance(text, str):
        return []
    if not is_real():
        return []

    result = complete(
        system=_ENTITY_SYSTEM,
        messages=[{"role": "user", "content": text[:20000]}],
        max_tokens=1024,
    )
    if not result.get("ok"):
        return []

    raw = result.get("text", "").strip()
    if not raw:
        return []
    # Tolerate accidental markdown fences.
    if raw.startswith("```"):
        raw = raw.strip("`")
        nl = raw.find("\n")
        if nl != -1:
            raw = raw[nl + 1 :]
        raw = raw.strip()

    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []

    out: list[dict] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        etype = str(item.get("type", "")).strip().lower()
        value = str(item.get("value", "")).strip()
        if etype and value:
            out.append({"type": etype, "value": value})
    return out

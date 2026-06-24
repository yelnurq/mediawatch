"""Tests for the Telegram collector.

These tests pass WITHOUT telethon installed (asserting graceful ``disabled``
fallback) and also exercise the real branch via monkeypatching of the async
collection routine and capability detection.
"""
from __future__ import annotations

import importlib

import pytest

telegram = importlib.import_module("app.collectors.telegram")


# ---------------------------------------------------------------------------
# Fallback / disabled behaviour
# ---------------------------------------------------------------------------
def test_mode_disabled_without_telethon(monkeypatch):
    monkeypatch.setattr(telegram, "has_module", lambda *a, **k: False)
    assert telegram.mode() == "disabled"


def test_mode_disabled_without_credentials(monkeypatch):
    monkeypatch.setattr(telegram, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(telegram, "env", lambda name, default="": "")
    assert telegram.mode() == "disabled"


def test_run_disabled_graceful(monkeypatch):
    # No telethon -> disabled, never raises, never touches the DB.
    monkeypatch.setattr(telegram, "has_module", lambda *a, **k: False)
    result = telegram.run("somechannel", limit=10)
    assert result["status"] == "disabled"
    assert result["provider"] == telegram.PROVIDER
    assert "reason" in result


def test_run_disabled_missing_creds(monkeypatch):
    monkeypatch.setattr(telegram, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(telegram, "env", lambda name, default="": "")
    result = telegram.run("somechannel")
    assert result["status"] == "disabled"


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def test_extract_text_features():
    feats = telegram._extract_text_features(
        "check https://example.com/x now #news #breaking via @some_user"
    )
    assert "https://example.com/x" in feats["urls"]
    assert "news" in feats["hashtags"]
    assert "breaking" in feats["hashtags"]
    assert "some_user" in feats["mentions"]


def test_normalize_entities_dedup():
    channel = {"username": "chan", "title": "Channel Title"}
    messages = [
        {
            "sender_username": "alice",
            "urls": ["https://a.test"],
            "hashtags": ["x"],
            "mentions": ["bob"],
            "forward": {"from_channel": "src_chan", "from_user": "carol"},
        },
        {
            "sender_username": "alice",  # duplicate sender
            "urls": ["https://a.test"],  # duplicate url
            "hashtags": [],
            "mentions": [],
            "forward": {},
        },
    ]
    ents = telegram._normalize_entities(channel, messages)
    keys = {(e["type"], e["value"]) for e in ents}
    assert ("telegram_channel", "chan") in keys
    assert ("telegram_user", "alice") in keys
    assert ("telegram_user", "bob") in keys
    assert ("telegram_channel", "src_chan") in keys
    assert ("url", "https://a.test") in keys
    # alice appears once despite two messages
    alice = [e for e in ents if e == {"type": "telegram_user", "value": "alice", "risk": 0.0}]
    assert len(alice) == 1


def test_to_iso_none():
    assert telegram._to_iso(None) is None


# ---------------------------------------------------------------------------
# Real branch (monkeypatched async collection)
# ---------------------------------------------------------------------------
def test_run_real_branch_monkeypatched(monkeypatch):
    monkeypatch.setattr(telegram, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(
        telegram,
        "env",
        lambda name, default="": {
            "TELEGRAM_API_ID": "123",
            "TELEGRAM_API_HASH": "abc",
        }.get(name, default),
    )

    fake_result = {
        "status": "ok",
        "provider": telegram.PROVIDER,
        "channel": {"id": 1, "username": "chan", "title": "T"},
        "messages": [
            {
                "id": 10,
                "text": "hi #news @bob https://x.test",
                "sender_username": "alice",
                "urls": ["https://x.test"],
                "hashtags": ["news"],
                "mentions": ["bob"],
                "forward": {},
                "reactions": [{"reaction": "👍", "count": 3}],
                "media": None,
            }
        ],
        "message_count": 1,
    }

    captured = {}

    def fake_run_async(coro):
        # Close the un-awaited coroutine to avoid a warning.
        try:
            coro.close()
        except Exception:
            pass
        return fake_result

    def fake_persist(external_id, raw_payload, entities):
        captured["external_id"] = external_id
        captured["raw_payload"] = raw_payload
        captured["entities"] = entities
        return {"raw_id": 1, "entities_persisted": len(entities)}

    monkeypatch.setattr(telegram, "_run_async", fake_run_async)
    monkeypatch.setattr(telegram, "_persist", fake_persist)

    result = telegram.run("chan", limit=5)
    assert result["status"] == "ok"
    assert result["message_count"] == 1
    assert result["entities_extracted"] >= 1
    assert result["entities_persisted"] == result["entities_extracted"]
    assert result["raw_id"] == 1
    assert captured["external_id"] == "chan"


def test_run_real_branch_runtime_error(monkeypatch):
    monkeypatch.setattr(telegram, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(
        telegram,
        "env",
        lambda name, default="": {
            "TELEGRAM_API_ID": "123",
            "TELEGRAM_API_HASH": "abc",
        }.get(name, default),
    )

    def boom(coro):
        try:
            coro.close()
        except Exception:
            pass
        raise RuntimeError("network down")

    monkeypatch.setattr(telegram, "_run_async", boom)
    result = telegram.run("chan")
    assert result["status"] == "error"
    assert "network down" in result["reason"]


def test_run_async_sync_context():
    # No running loop -> should execute coroutine to completion.
    async def coro():
        return {"ok": True}

    assert telegram._run_async(coro()) == {"ok": True}

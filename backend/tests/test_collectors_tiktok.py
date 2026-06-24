"""Tests for the TikTok collector.

These pass WITHOUT httpx credentials / playwright installed (asserting graceful
``disabled`` fallback), and exercise the real Research-API branch by
monkeypatching the HTTP layer and using an in-memory SQLite database.
"""
from __future__ import annotations

import importlib

import pytest

tiktok = importlib.import_module("app.collectors.tiktok")


# ---------------------------------------------------------------------------
# Capability / mode detection
# ---------------------------------------------------------------------------
def test_mode_disabled_without_creds(monkeypatch):
    monkeypatch.setattr(tiktok, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(tiktok, "env", lambda name, default="": "")
    monkeypatch.setattr(tiktok, "env_flag", lambda name, default=False: False)
    assert tiktok.mode() == "disabled"


def test_mode_real_with_creds(monkeypatch):
    monkeypatch.setattr(tiktok, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(tiktok, "env", lambda name, default="": "secret")
    assert tiktok.mode() == "real"


def test_mode_fallback_with_playwright(monkeypatch):
    # No creds, but Playwright enabled + installed.
    monkeypatch.setattr(tiktok, "env", lambda name, default="": "")
    monkeypatch.setattr(tiktok, "env_flag", lambda name, default=False: True)
    monkeypatch.setattr(tiktok, "has_module", lambda *a, **k: True)
    assert tiktok.mode() == "fallback"


def test_run_disabled(monkeypatch):
    monkeypatch.setattr(tiktok, "_research_ready", lambda: False)
    monkeypatch.setattr(tiktok, "_playwright_ready", lambda: False)

    class _Sess:
        def rollback(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(tiktok, "SessionLocal", lambda: _Sess())
    result = tiktok.run("bitcoin scam")
    assert result["status"] == "disabled"
    assert "reason" in result
    assert result["collected"] == 0


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def test_parse_int():
    assert tiktok._parse_int("123") == 123
    assert tiktok._parse_int(None) == 0
    assert tiktok._parse_int("x") == 0


def test_build_query_username_and_keyword():
    q = tiktok._build_query("crypto", "@scammer")
    fields = {c["field_name"] for c in q["and"]}
    assert fields == {"username", "keyword"}
    uname = next(c for c in q["and"] if c["field_name"] == "username")
    assert uname["field_values"] == ["scammer"]


def test_normalize_research():
    norm = tiktok._normalize_research(
        {
            "id": "777",
            "username": "scammer",
            "video_description": "Guaranteed 500% crypto returns",
            "voice_to_text": "send your money now",
            "view_count": 100000,
            "like_count": 5000,
            "share_count": 200,
            "comment_count": 30,
            "duration": 45,
        }
    )
    assert norm["external_id"] == "777"
    assert norm["account_handle"] == "scammer"
    assert norm["transcript"] == "send your money now"
    assert norm["metrics"]["views"] == 100000
    assert norm["url"] == "https://www.tiktok.com/@scammer/video/777"


def test_normalize_scraped():
    norm = tiktok._normalize_scraped(
        {
            "id": "888",
            "desc": "free money click here",
            "author": {"uniqueId": "fraudster"},
            "stats": {
                "playCount": 4242,
                "diggCount": 12,
                "shareCount": 3,
                "commentCount": 1,
            },
            "video": {"duration": 30},
        }
    )
    assert norm["external_id"] == "888"
    assert norm["account_handle"] == "fraudster"
    assert norm["metrics"]["views"] == 4242
    assert norm["metrics"]["duration_seconds"] == 30


def test_collect_item_modules():
    blob = {"ItemModule": {"1": {"id": "1", "desc": "a"}, "2": {"id": "2", "desc": "b"}}}
    items = tiktok._collect_item_modules(blob)
    assert len(items) == 2
    assert {i["id"] for i in items} == {"1", "2"}


def test_run_username_vs_query_routing(monkeypatch):
    captured = {}

    def fake_research(db, query, username, max_results):
        captured["query"] = query
        captured["username"] = username
        return {"status": "ok", "collected": 0}

    monkeypatch.setattr(tiktok, "_research_ready", lambda: True)
    monkeypatch.setattr(tiktok, "_research_collect", fake_research)

    class _Sess:
        def rollback(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(tiktok, "SessionLocal", lambda: _Sess())

    tiktok.run("@scammer")
    assert captured == {"query": "", "username": "@scammer"}

    tiktok.run("crypto scam giveaway")
    assert captured == {"query": "crypto scam giveaway", "username": ""}


# ---------------------------------------------------------------------------
# Real Research-API branch — monkeypatched httpx + in-memory DB
# ---------------------------------------------------------------------------
class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


@pytest.fixture()
def memory_db(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base
    import app.models  # noqa: F401 — register core tables
    import app.models_collect  # noqa: F401 — register collector tables

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    monkeypatch.setattr(tiktok, "SessionLocal", TestSession)
    return TestSession


def test_run_real_branch(monkeypatch, memory_db):
    import sys
    import types

    def fake_post(url, *args, **kwargs):
        if url == tiktok.TOKEN_URL:
            return _FakeResp({"access_token": "tok-123", "expires_in": 7200})
        return _FakeResp(
            {
                "data": {
                    "videos": [
                        {
                            "id": "555",
                            "username": "scammer",
                            "video_description": "Guaranteed 500% returns t.me/scamchan",
                            "voice_to_text": "send money now",
                            "view_count": 250000,
                            "like_count": 9000,
                            "share_count": 400,
                            "comment_count": 50,
                            "duration": 60,
                        }
                    ]
                }
            }
        )

    fake_httpx = types.ModuleType("httpx")
    fake_httpx.post = fake_post
    monkeypatch.setitem(sys.modules, "httpx", fake_httpx)

    monkeypatch.setattr(tiktok, "_research_ready", lambda: True)
    monkeypatch.setattr(tiktok, "_playwright_ready", lambda: False)
    monkeypatch.setattr(tiktok, "env", lambda name, default="": "secret")

    result = tiktok.run("crypto scam giveaway", max_results=5)
    assert result["status"] == "ok"
    assert result["mode"] == "real"
    assert result["collected"] == 1
    assert result["items"][0]["external_id"] == "555"

    from app.models import Case, Source, Video
    from app.models_collect import CollectedVideo, RawPayload

    db = memory_db()
    try:
        assert db.query(Video).count() == 1
        assert db.query(Case).count() == 1
        assert db.get(Source, tiktok.SOURCE_ID) is not None
        assert db.query(CollectedVideo).count() == 1
        assert db.query(RawPayload).count() >= 1
        cv = db.query(CollectedVideo).first()
        assert cv.external_id == "555"
        assert cv.metrics["views"] == 250000
    finally:
        db.close()


def test_run_real_branch_auth_failure(monkeypatch, memory_db):
    import sys
    import types

    def fake_post(url, *args, **kwargs):
        return _FakeResp({})  # no access_token -> auth failure

    fake_httpx = types.ModuleType("httpx")
    fake_httpx.post = fake_post
    monkeypatch.setitem(sys.modules, "httpx", fake_httpx)

    monkeypatch.setattr(tiktok, "_research_ready", lambda: True)
    monkeypatch.setattr(tiktok, "_playwright_ready", lambda: False)
    monkeypatch.setattr(tiktok, "env", lambda name, default="": "secret")

    result = tiktok.run("crypto scam", max_results=5)
    assert result["status"] == "error"
    assert result["collected"] == 0

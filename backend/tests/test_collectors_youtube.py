"""Tests for the YouTube collector & shared collector infrastructure.

These pass WITHOUT google-api-python-client / youtube-transcript-api installed
(asserting graceful ``disabled`` fallback), and exercise the real branch by
monkeypatching the google API client and using an in-memory SQLite database.
"""
from __future__ import annotations

import importlib

import pytest

youtube = importlib.import_module("app.collectors.youtube")


# ---------------------------------------------------------------------------
# Disabled / fallback behaviour
# ---------------------------------------------------------------------------
def test_mode_disabled_without_googleapiclient(monkeypatch):
    monkeypatch.setattr(youtube, "has_module", lambda *a, **k: False)
    assert youtube.mode() == "disabled"


def test_mode_disabled_without_key(monkeypatch):
    monkeypatch.setattr(youtube, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(youtube, "env", lambda name, default="": "")
    assert youtube.mode() == "disabled"


def test_run_disabled_no_dep(monkeypatch):
    monkeypatch.setattr(youtube, "has_module", lambda *a, **k: False)
    result = youtube.run(query="bitcoin scam")
    assert result["status"] == "disabled"
    assert "reason" in result


def test_run_disabled_no_key(monkeypatch):
    monkeypatch.setattr(youtube, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(youtube, "env", lambda name, default="": "")
    result = youtube.run(query="bitcoin scam")
    assert result["status"] == "disabled"


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def test_iso8601_duration():
    assert youtube._iso8601_duration_seconds("PT1H2M3S") == 3723
    assert youtube._iso8601_duration_seconds("PT45S") == 45
    assert youtube._iso8601_duration_seconds("PT10M") == 600
    assert youtube._iso8601_duration_seconds("") == 0
    assert youtube._iso8601_duration_seconds("garbage") == 0


def test_parse_int():
    assert youtube._parse_int("123") == 123
    assert youtube._parse_int(None) == 0
    assert youtube._parse_int("x") == 0


def test_fetch_transcript_no_dep(monkeypatch):
    monkeypatch.setattr(youtube, "has_module", lambda *a, **k: False)
    assert youtube._fetch_transcript("abc") == ""


# ---------------------------------------------------------------------------
# Real branch — monkeypatched google client + in-memory DB
# ---------------------------------------------------------------------------
class _FakeExecutable:
    def __init__(self, resp):
        self._resp = resp

    def execute(self):
        return self._resp


class _FakeSearch:
    def list(self, **kwargs):
        if kwargs.get("type") == "channel":
            return _FakeExecutable({"items": [{"id": {"channelId": "UCxxxx"}}]})
        return _FakeExecutable(
            {"items": [{"id": {"videoId": "VID123"}, "snippet": {"title": "t"}}]}
        )


class _FakeVideos:
    def list(self, **kwargs):
        return _FakeExecutable(
            {
                "items": [
                    {
                        "id": "VID123",
                        "snippet": {
                            "title": "Guaranteed 500% crypto returns t.me/scamchan",
                            "description": "join now",
                            "channelTitle": "ScamChannel",
                        },
                        "statistics": {
                            "viewCount": "100000",
                            "likeCount": "5000",
                            "commentCount": "120",
                        },
                        "contentDetails": {"duration": "PT2M30S"},
                    }
                ]
            }
        )


class _FakeYouTube:
    def search(self):
        return _FakeSearch()

    def videos(self):
        return _FakeVideos()

    def channels(self):
        class _C:
            def list(self, **kwargs):
                return _FakeExecutable({"items": [{"id": "UChandle"}]})

        return _C()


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

    # Point the collector at the in-memory session factory.
    monkeypatch.setattr(youtube, "SessionLocal", TestSession)
    return TestSession


def test_run_real_branch(monkeypatch, memory_db):
    monkeypatch.setattr(youtube, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(youtube, "env", lambda name, default="": "FAKEKEY")
    monkeypatch.setattr(youtube, "_fetch_transcript", lambda vid: "transcript text")

    # Lazy import inside run() is `from googleapiclient.discovery import build`.
    import sys
    import types

    fake_mod = types.ModuleType("googleapiclient")
    fake_disc = types.ModuleType("googleapiclient.discovery")
    fake_disc.build = lambda *a, **k: _FakeYouTube()
    fake_mod.discovery = fake_disc
    monkeypatch.setitem(sys.modules, "googleapiclient", fake_mod)
    monkeypatch.setitem(sys.modules, "googleapiclient.discovery", fake_disc)

    result = youtube.run(query="crypto scam", max_results=5)
    assert result["status"] == "ok"
    assert result["mode"] == "real"
    assert result["collected"] == 1
    assert result["items"][0]["external_id"] == "VID123"

    # Verify rows landed in the DB.
    from app.models import Case, Source, Video
    from app.models_collect import CollectedVideo, RawPayload

    db = memory_db()
    try:
        assert db.query(Video).count() == 1
        assert db.query(Case).count() == 1
        assert db.get(Source, youtube.SOURCE_ID) is not None
        assert db.query(CollectedVideo).count() == 1
        assert db.query(RawPayload).count() >= 1
        cv = db.query(CollectedVideo).first()
        assert cv.external_id == "VID123"
        assert cv.metrics["views"] == 100000
    finally:
        db.close()


def test_run_no_query_no_channel(monkeypatch, memory_db):
    monkeypatch.setattr(youtube, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(youtube, "env", lambda name, default="": "FAKEKEY")

    import sys
    import types

    fake_mod = types.ModuleType("googleapiclient")
    fake_disc = types.ModuleType("googleapiclient.discovery")
    fake_disc.build = lambda *a, **k: _FakeYouTube()
    fake_mod.discovery = fake_disc
    monkeypatch.setitem(sys.modules, "googleapiclient", fake_mod)
    monkeypatch.setitem(sys.modules, "googleapiclient.discovery", fake_disc)

    result = youtube.run(query="", channel="", max_results=5)
    assert result["status"] == "ok"
    assert result["collected"] == 0


# ---------------------------------------------------------------------------
# Router resolution degrades gracefully for missing collector modules
# ---------------------------------------------------------------------------
def test_router_invoke_unknown_platform():
    from app.routers import collectors as col

    out = col._invoke("instagram", handle="x", max_results=1)
    assert out["status"] in ("disabled", "ok", "error")
    assert out["platform"] == "instagram"

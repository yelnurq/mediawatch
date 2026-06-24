"""Tests for the Instagram collector.

These pass WITHOUT httpx / playwright credentials configured (asserting the
graceful ``disabled`` fallback) and exercise the real Graph-API branch by
monkeypatching httpx and using an in-memory SQLite database.
"""
from __future__ import annotations

import importlib

import pytest

instagram = importlib.import_module("app.collectors.instagram")


# ---------------------------------------------------------------------------
# Capability / mode
# ---------------------------------------------------------------------------
def test_mode_disabled_without_creds(monkeypatch):
    monkeypatch.setattr(instagram, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(instagram, "env", lambda name, default="": "")
    monkeypatch.setattr(instagram, "env_flag", lambda name, default=False: False)
    assert instagram.mode() == "disabled"


def test_mode_real_with_graph_creds(monkeypatch):
    monkeypatch.setattr(instagram, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(
        instagram, "env", lambda name, default="": "tok" if name in (
            "IG_ACCESS_TOKEN", "IG_BUSINESS_ID"
        ) else default,
    )
    assert instagram.mode() == "real"


def test_mode_fallback_with_playwright(monkeypatch):
    monkeypatch.setattr(instagram, "env", lambda name, default="": "")
    monkeypatch.setattr(instagram, "env_flag", lambda name, default=False: True)
    monkeypatch.setattr(instagram, "has_module", lambda *a, **k: True)
    assert instagram.mode() == "fallback"


def test_run_disabled_no_creds(monkeypatch):
    monkeypatch.setattr(instagram, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(instagram, "env", lambda name, default="": "")
    monkeypatch.setattr(instagram, "env_flag", lambda name, default=False: False)
    result = instagram.run(target="@scammer")
    assert result["status"] == "disabled"
    assert "reason" in result


def test_run_disabled_no_httpx(monkeypatch):
    monkeypatch.setattr(instagram, "has_module", lambda *a, **k: False)
    monkeypatch.setattr(instagram, "env", lambda name, default="": "tok")
    monkeypatch.setattr(instagram, "env_flag", lambda name, default=False: False)
    result = instagram.run(target="#crypto")
    assert result["status"] == "disabled"


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def test_extract_hashtags():
    tags = instagram.extract_hashtags("Get rich #Crypto #crypto #InvestNow now!")
    assert tags == ["crypto", "investnow"]
    assert instagram.extract_hashtags("") == []
    assert instagram.extract_hashtags("no tags here") == []


def test_parse_int():
    assert instagram._parse_int("123") == 123
    assert instagram._parse_int("12.9") == 12
    assert instagram._parse_int(None) == 0
    assert instagram._parse_int("x") == 0


def test_normalize_graph_item():
    item = {
        "id": "media_1",
        "caption": "100% guaranteed returns #invest",
        "permalink": "https://www.instagram.com/p/ABC/",
        "like_count": "500",
        "comments_count": 12,
        "video_view_count": "9000",
        "video_duration": "30",
    }
    norm = instagram._normalize_graph_item(item, "scampage", "src_instagram", 7)
    assert norm["platform"] == "instagram"
    assert norm["external_id"] == "media_1"
    assert norm["account_handle"] == "scampage"
    assert norm["metrics"]["views"] == 9000
    assert norm["metrics"]["likes"] == 500
    assert norm["metrics"]["comments"] == 12
    assert norm["metrics"]["duration_seconds"] == 30
    assert "invest" in norm["hashtags"]
    assert norm["raw_payload_id"] == 7


def test_parse_shared_data_post():
    shared = {
        "entry_data": {
            "PostPage": [
                {
                    "graphql": {
                        "shortcode_media": {
                            "id": "9",
                            "shortcode": "XYZ",
                            "owner": {"username": "scammer"},
                            "edge_media_to_caption": {
                                "edges": [{"node": {"text": "buy now #scam"}}]
                            },
                            "edge_media_preview_like": {"count": 42},
                            "edge_media_to_parent_comment": {"count": 3},
                            "video_view_count": 1000,
                            "video_duration": 15.0,
                        }
                    }
                }
            ]
        }
    }
    items = instagram._parse_shared_data(shared, 10)
    assert len(items) == 1
    assert items[0]["handle"] == "scammer"
    assert items[0]["caption"] == "buy now #scam"
    assert items[0]["likes"] == 42
    assert items[0]["duration_seconds"] == 15


# ---------------------------------------------------------------------------
# Real branch — monkeypatched httpx Graph client + in-memory DB
# ---------------------------------------------------------------------------
class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class _FakeClient:
    """Stand-in for httpx.Client driving the Business Discovery edge."""

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, params=None):
        params = params or {}
        # Business discovery request carries a "fields" with business_discovery(...)
        if "business_discovery" in params.get("fields", ""):
            return _FakeResponse(
                {
                    "business_discovery": {
                        "username": "scammer",
                        "media": {
                            "data": [
                                {
                                    "id": "media_1",
                                    "caption": "Guaranteed 500% returns #crypto",
                                    "permalink": "https://www.instagram.com/p/ABC/",
                                    "like_count": 500,
                                    "comments_count": 30,
                                    "media_type": "VIDEO",
                                }
                            ]
                        },
                    }
                }
            )
        return _FakeResponse({"data": []})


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
    monkeypatch.setattr(instagram, "SessionLocal", TestSession)
    return TestSession


def test_run_real_graph_branch(monkeypatch, memory_db):
    monkeypatch.setattr(instagram, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(
        instagram, "env",
        lambda name, default="": "tok" if name in (
            "IG_ACCESS_TOKEN", "IG_BUSINESS_ID"
        ) else default,
    )

    import sys
    import types

    fake_httpx = types.ModuleType("httpx")
    fake_httpx.Client = _FakeClient
    monkeypatch.setitem(sys.modules, "httpx", fake_httpx)

    result = instagram.run(target="@scammer", max_results=5)
    assert result["status"] == "ok"
    assert result["mode"] == "real"
    assert result["collected"] == 1
    assert result["items"][0]["external_id"] == "media_1"

    from app.models import Case, Source, Video
    from app.models_collect import CollectedVideo, RawPayload

    db = memory_db()
    try:
        assert db.query(Video).count() == 1
        assert db.query(Case).count() == 1
        assert db.get(Source, instagram.SOURCE_ID) is not None
        assert db.query(CollectedVideo).count() == 1
        assert db.query(RawPayload).count() >= 1
        cv = db.query(CollectedVideo).first()
        assert cv.external_id == "media_1"
        assert cv.metrics["likes"] == 500
    finally:
        db.close()


def test_run_real_graph_empty_hashtag(monkeypatch, memory_db):
    monkeypatch.setattr(instagram, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(
        instagram, "env",
        lambda name, default="": "tok" if name in (
            "IG_ACCESS_TOKEN", "IG_BUSINESS_ID"
        ) else default,
    )

    import sys
    import types

    fake_httpx = types.ModuleType("httpx")
    fake_httpx.Client = _FakeClient
    monkeypatch.setitem(sys.modules, "httpx", fake_httpx)

    result = instagram.run(target="#crypto", max_results=5)
    assert result["status"] == "ok"
    assert result["collected"] == 0

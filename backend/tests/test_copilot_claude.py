"""Tests for the Claude-powered copilot v2 (component: copilot-claude).

These pass WITHOUT the optional ``anthropic`` dependency installed:
  * the rule-based fallback is asserted with no API key (and grounded in an
    in-memory SQLite DB);
  * the real Claude tool-use loop + citation extraction is asserted by
    monkeypatching ``app.providers.llm.complete`` (so the test exercises the
    router's loop, dispatch, and citation logic without the SDK or network).

All DB usage is guarded behind an in-memory SQLite session created per-test.
"""
from __future__ import annotations

import sys
import types

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import copilot_rag
from app.providers import llm
from app.routers import copilot_v2


# ---------------------------------------------------------------------------
# In-memory DB fixture with a minimal, FK-satisfying graph of rows.
# ---------------------------------------------------------------------------
@pytest.fixture()
def db():
    from app.database import Base
    import app.models  # noqa: F401  ensure core tables registered

    try:
        import app.models_ocr  # noqa: F401  optional table
    except Exception:  # noqa: BLE001
        pass

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    from app.models import (
        Account,
        Alert,
        Campaign,
        Case,
        CaseEntity,
        Entity,
        Video,
    )

    acc = Account(id="acc1", username="scammer1", display_name="Scam One", platform="tiktok")
    camp = Campaign(id="camp1", name="GoldRush", category="investment_fraud", risk=88.0,
                    estimated_reach=120000, explanation="Coordinated fake-investment ring.")
    vid = Video(id="vid1", title="Double your money", platform="tiktok",
                account_id="acc1", campaign_id="camp1",
                transcript="Send USDT to our wallet and double your investment today.")
    case = Case(id="CASE-1", video_id="vid1", category="investment_fraud",
                severity="critical", status="open", risk_score=91.0, confidence=87.0,
                risk_speech=80, risk_ocr=70, risk_visual=40, risk_metadata=55, risk_network=90,
                summary="Classic double-your-money investment scam funneling to crypto wallets.",
                verdict="High-confidence investment fraud.",
                risk_factors=["promises guaranteed returns", "crypto-only payment"],
                recommendations=["report to platform", "freeze associated wallets"])
    wallet = Entity(id="ent_w", type="wallet", value="0xabc123", risk=0.9, notes="Reused wallet")
    tg = Entity(id="ent_t", type="telegram", value="@goldrush", risk=0.7)
    alert = Alert(id=1, case_id="CASE-1", title="Wallet on watchlist",
                  detail="0xabc123 matched a high-severity watchlist term.", severity="critical")

    session.add_all([acc, camp, vid, case, wallet, tg, alert])
    session.add_all([
        CaseEntity(case_id="CASE-1", entity_id="ent_w"),
        CaseEntity(case_id="CASE-1", entity_id="ent_t"),
    ])
    session.commit()
    try:
        yield session
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Capability gating
# ---------------------------------------------------------------------------
def test_llm_mode_disabled_without_module(monkeypatch):
    monkeypatch.setattr(llm, "has_module", lambda *names: False)
    assert llm.mode() == "disabled"
    assert llm.is_real() is False


def test_llm_mode_fallback_without_key(monkeypatch):
    monkeypatch.setattr(llm, "has_module", lambda *names: True)
    monkeypatch.setattr(llm, "env", lambda name, default="": "" if name == "ANTHROPIC_API_KEY" else default)
    assert llm.mode() == "fallback"
    assert llm.is_real() is False


def test_llm_mode_real_with_module_and_key(monkeypatch):
    monkeypatch.setattr(llm, "has_module", lambda *names: True)
    monkeypatch.setattr(
        llm, "env",
        lambda name, default="": "sk-test" if name == "ANTHROPIC_API_KEY" else default,
    )
    assert llm.mode() == "real"
    assert llm.is_real() is True


def test_llm_complete_disabled_returns_structured(monkeypatch):
    monkeypatch.setattr(llm, "has_module", lambda *names: False)
    llm.reset_client()
    out = llm.complete("sys", [{"role": "user", "content": "hi"}])
    assert out["ok"] is False
    assert out["mode"] == "disabled"
    assert out["text"] == ""
    assert out["tool_calls"] == []
    assert "reason" in out


# ---------------------------------------------------------------------------
# Lazy client construction with a fully faked anthropic SDK.
# ---------------------------------------------------------------------------
def _install_fake_anthropic(monkeypatch, scripted_responses):
    """Install a fake ``anthropic`` module whose client returns scripted msgs.

    ``scripted_responses`` is a list of objects with ``.content``,
    ``.stop_reason`` and ``.usage`` — consumed one per ``messages.create`` call.
    """
    calls = {"create": []}

    class _Usage:
        input_tokens = 10
        output_tokens = 20

    class _Messages:
        def create(self, **kwargs):
            calls["create"].append(kwargs)
            return scripted_responses.pop(0)

    class _Client:
        def __init__(self, *a, **k):
            self.messages = _Messages()

    fake = types.ModuleType("anthropic")
    fake.Anthropic = _Client
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    monkeypatch.setattr(llm, "has_module", lambda *names: True)
    monkeypatch.setattr(
        llm, "env",
        lambda name, default="": "sk-test" if name == "ANTHROPIC_API_KEY" else default,
    )
    llm.reset_client()
    return calls, _Usage


class _TextBlock:
    type = "text"

    def __init__(self, text):
        self.text = text


class _ToolUseBlock:
    type = "tool_use"

    def __init__(self, id, name, input):
        self.id = id
        self.name = name
        self.input = input


class _Msg:
    def __init__(self, content, stop_reason, usage):
        self.content = content
        self.stop_reason = stop_reason
        self.usage = usage


def test_llm_complete_real_normalizes_tool_use(monkeypatch):
    _, Usage = _install_fake_anthropic(
        monkeypatch,
        [
            _Msg(
                content=[
                    _TextBlock("Let me check the entities."),
                    _ToolUseBlock("toolu_1", "search_entities", {"case_id": "CASE-1"}),
                ],
                stop_reason="tool_use",
                usage=Usage(),
            )
        ],
    )
    out = llm.complete("sys", [{"role": "user", "content": "entities?"}], tools=[{"name": "x"}])
    assert out["ok"] is True
    assert out["mode"] == "real"
    assert out["stop_reason"] == "tool_use"
    assert "check the entities" in out["text"]
    assert len(out["tool_calls"]) == 1
    assert out["tool_calls"][0]["name"] == "search_entities"
    assert out["tool_calls"][0]["input"] == {"case_id": "CASE-1"}
    assert out["usage"]["input_tokens"] == 10


def test_llm_complete_real_api_error_degrades(monkeypatch):
    class _Messages:
        def create(self, **kwargs):
            raise RuntimeError("network down")

    class _Client:
        def __init__(self, *a, **k):
            self.messages = _Messages()

    fake = types.ModuleType("anthropic")
    fake.Anthropic = _Client
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    monkeypatch.setattr(llm, "has_module", lambda *names: True)
    monkeypatch.setattr(
        llm, "env",
        lambda name, default="": "sk-test" if name == "ANTHROPIC_API_KEY" else default,
    )
    llm.reset_client()
    out = llm.complete("sys", [{"role": "user", "content": "hi"}])
    assert out["ok"] is False
    assert out["mode"] == "fallback"
    assert "network down" in out["reason"]


# ---------------------------------------------------------------------------
# RAG retrieval (real DB)
# ---------------------------------------------------------------------------
def test_retrieve_assembles_evidence_chunks(db):
    chunks = copilot_rag.retrieve(db, "CASE-1", query="wallet")
    kinds = {c["kind"] for c in chunks}
    assert "case" in kinds
    assert "entity" in kinds
    assert "campaign" in kinds
    assert "alert" in kinds
    assert "transcript" in kinds
    # The case chunk is always first.
    assert chunks[0]["kind"] == "case"
    # Every chunk carries an id and a ref.
    assert all(c["id"] and c["ref"] for c in chunks)


def test_search_helpers_real_db(db):
    assert any(c["id"] == "CASE-1" for c in copilot_rag.search_cases(db, "investment"))
    ents = copilot_rag.search_entities(db, "0xabc", case_id="CASE-1")
    assert any(e["value"] == "0xabc123" for e in ents)
    camp = copilot_rag.get_campaign(db, "CASE-1")
    assert camp["name"] == "GoldRush"
    alerts = copilot_rag.get_alerts(db, "CASE-1")
    assert any(a["title"] == "Wallet on watchlist" for a in alerts)


def test_retrieve_empty_for_unknown_case(db):
    assert copilot_rag.retrieve(db, "NOPE") == []


# ---------------------------------------------------------------------------
# Router fallback (no key) — grounded, never 500.
# ---------------------------------------------------------------------------
def test_router_fallback_entities(monkeypatch, db):
    monkeypatch.setattr(copilot_v2.llm, "is_real", lambda: False)
    from app.schemas import CopilotRequest

    out = copilot_v2.copilot_v2(CopilotRequest(message="show linked entities", case_id="CASE-1"), db=db)
    assert out["mode"] == "fallback"
    assert "0xabc123" in out["reply"] or "@goldrush" in out["reply"]
    refs = {c["ref"] for c in out["citations"]}
    assert "/entities/ent_w" in refs or "/cases/CASE-1" in refs


def test_router_fallback_campaign(monkeypatch, db):
    monkeypatch.setattr(copilot_v2.llm, "is_real", lambda: False)
    from app.schemas import CopilotRequest

    out = copilot_v2.copilot_v2(CopilotRequest(message="summarize the campaign", case_id="CASE-1"), db=db)
    assert out["mode"] == "fallback"
    assert "GoldRush" in out["reply"]
    assert any(c["ref"] == "/campaigns/camp1" for c in out["citations"])


def test_router_fallback_platform_level(monkeypatch, db):
    monkeypatch.setattr(copilot_v2.llm, "is_real", lambda: False)
    from app.schemas import CopilotRequest

    out = copilot_v2.copilot_v2(CopilotRequest(message="investment", case_id=None), db=db)
    assert out["mode"] == "fallback"
    assert any(c["ref"] == "/cases/CASE-1" for c in out["citations"])


# ---------------------------------------------------------------------------
# Router real tool-use loop (llm.complete monkeypatched) — loop + citations.
# ---------------------------------------------------------------------------
def test_router_real_tool_loop_and_citations(monkeypatch, db):
    # Turn 1: model asks to call search_entities. Turn 2: final answer.
    scripted = [
        {
            "ok": True,
            "mode": "real",
            "stop_reason": "tool_use",
            "text": "Checking the linked entities.",
            "tool_calls": [
                {"id": "toolu_1", "name": "search_entities", "input": {"case_id": "CASE-1"}}
            ],
            "content": [
                {"type": "text", "text": "Checking the linked entities."},
                {"type": "tool_use", "id": "toolu_1", "name": "search_entities",
                 "input": {"case_id": "CASE-1"}},
            ],
            "reason": "",
            "usage": {},
        },
        {
            "ok": True,
            "mode": "real",
            "stop_reason": "end_turn",
            "text": "CASE-1 funnels victims to wallet 0xabc123 (/entities/ent_w).",
            "tool_calls": [],
            "content": [{"type": "text",
                         "text": "CASE-1 funnels victims to wallet 0xabc123 (/entities/ent_w)."}],
            "reason": "",
            "usage": {},
        },
    ]
    captured = {"calls": []}

    def fake_complete(system, messages, tools=None, **kwargs):
        captured["calls"].append({"system": system, "messages": messages, "tools": tools})
        return scripted.pop(0)

    monkeypatch.setattr(copilot_v2.llm, "is_real", lambda: True)
    monkeypatch.setattr(copilot_v2.llm, "complete", fake_complete)

    from app.schemas import CopilotRequest

    out = copilot_v2.copilot_v2(
        CopilotRequest(message="what entities are linked?", case_id="CASE-1"), db=db
    )

    assert out["mode"] == "real"
    assert "0xabc123" in out["reply"]
    # The loop ran twice (one tool call, then the final answer).
    assert len(captured["calls"]) == 2
    # The tool was actually invoked and traced.
    assert any(t["name"] == "search_entities" for t in out["tool_trace"])
    # Citations were extracted from seeded evidence (case + entities present).
    refs = {c["ref"] for c in out["citations"]}
    assert "/cases/CASE-1" in refs
    assert "/entities/ent_w" in refs
    # The second LLM turn received a tool_result block echoing the assistant turn.
    second_messages = captured["calls"][1]["messages"]
    roles = [m["role"] for m in second_messages]
    assert roles == ["user", "assistant", "user"]
    tool_result_turn = second_messages[2]["content"]
    assert isinstance(tool_result_turn, list)
    assert tool_result_turn[0]["type"] == "tool_result"
    assert tool_result_turn[0]["tool_use_id"] == "toolu_1"


def test_router_real_loop_llm_failure_degrades(monkeypatch, db):
    monkeypatch.setattr(copilot_v2.llm, "is_real", lambda: True)
    monkeypatch.setattr(
        copilot_v2.llm, "complete",
        lambda *a, **k: {"ok": False, "mode": "fallback", "reason": "boom",
                         "text": "", "tool_calls": [], "content": [], "stop_reason": "", "usage": {}},
    )
    from app.schemas import CopilotRequest

    out = copilot_v2.copilot_v2(CopilotRequest(message="why suspicious?", case_id="CASE-1"), db=db)
    # Degrades cleanly to the rule-based answer.
    assert out["mode"] == "fallback"
    assert out["reply"]


def test_dispatch_tool_backed_by_real_db(db):
    res = copilot_v2._dispatch_tool("search_entities", {"case_id": "CASE-1"}, db, "CASE-1")
    assert "results" in res
    assert any(e["value"] == "0xabc123" for e in res["results"])

    res2 = copilot_v2._dispatch_tool("get_campaign", {"case_id": "CASE-1"}, db, "CASE-1")
    assert res2["campaign"]["name"] == "GoldRush"

    res3 = copilot_v2._dispatch_tool("get_alerts", {}, db, "CASE-1")
    assert any(a["title"] == "Wallet on watchlist" for a in res3["alerts"])

    res4 = copilot_v2._dispatch_tool("bogus_tool", {}, db, "CASE-1")
    assert "error" in res4


def test_status_endpoint(monkeypatch):
    monkeypatch.setattr(copilot_v2.llm, "mode", lambda: "fallback")
    monkeypatch.setattr(copilot_v2.llm, "is_real", lambda: False)
    monkeypatch.setattr(copilot_v2, "env", lambda name, default="": "")
    out = copilot_v2.copilot_v2_status()
    assert out["mode"] == "fallback"
    assert "search_cases" in out["tools"]
    assert out["has_key"] is False

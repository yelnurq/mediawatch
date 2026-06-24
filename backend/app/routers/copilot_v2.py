"""Copilot v2 — Claude-powered investigative assistant with RAG + tool use.

``POST /copilot/v2`` runs a real Anthropic Claude tool-use loop. The model is
seeded with retrieved evidence (via :mod:`app.copilot_rag`) and may call five
tools, each backed by a REAL database query:

  * ``search_cases``      -> app.copilot_rag.search_cases
  * ``search_entities``   -> app.copilot_rag.search_entities
  * ``search_graph``      -> app.copilot_rag.search_graph
  * ``get_campaign``      -> app.copilot_rag.get_campaign
  * ``get_alerts``        -> app.copilot_rag.get_alerts

The system prompt forbids fabrication and requires the model to ground every
claim in retrieved evidence and return citations (a list of ``{label, ref}``).

When ``ANTHROPIC_API_KEY`` (or the ``anthropic`` package) is missing, the
endpoint returns a grounded, rule-based answer with ``mode="fallback"`` — reusing
the deterministic logic style of :mod:`app.routers.copilot`. It never returns a
500: unavailable capability yields a 200 JSON body with ``mode`` set
appropriately.
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import copilot_rag
from app.capabilities import env, record
from app.database import get_db
from app.providers import llm
from app.schemas import CopilotRequest

logger = logging.getLogger("amw.routers.copilot_v2")

router = APIRouter(tags=["copilot"])

_PROVIDER = "copilot-v2"
_MAX_TOOL_ITERATIONS = 6

SUGGESTIONS = [
    "Why is this suspicious?",
    "Summarize the campaign.",
    "Show linked entities.",
    "Explain the risk score.",
    "What are the recommended actions?",
]

SYSTEM_PROMPT = (
    "You are the investigative copilot for an AI media-watch fraud platform. "
    "You assist analysts investigating coordinated investment-fraud and illegal-"
    "gambling promotion networks.\n\n"
    "STRICT RULES:\n"
    "1. Answer ONLY from the retrieved evidence provided in the conversation and "
    "from the results of the tools you call. Never invent facts, numbers, "
    "entities, wallet addresses, names, or campaign details.\n"
    "2. If the evidence does not contain the answer, say so plainly and suggest "
    "which tool could find it — do not guess.\n"
    "3. Every substantive claim must be grounded in a specific evidence chunk or "
    "tool result. Reference evidence by its ref (e.g. /cases/CASE-1).\n"
    "4. Be concise and analytical. Lead with the answer.\n"
    "5. When you have gathered enough evidence, produce a final answer. Do NOT "
    "call tools you do not need.\n\n"
    "The tools (search_cases, search_entities, search_graph, get_campaign, "
    "get_alerts) all query the live investigation database. Use them to retrieve "
    "additional grounded evidence before answering when the seeded evidence is "
    "insufficient."
)

# ---------------------------------------------------------------------------
# Tool definitions (Anthropic input_schema shape)
# ---------------------------------------------------------------------------
TOOLS = [
    {
        "name": "search_cases",
        "description": (
            "Search investigation cases by free-text query against id, category, "
            "summary and verdict. Returns cases ordered by risk score (highest "
            "first). Use to find related or higher-risk cases."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Free-text search; empty for top cases."},
                "limit": {"type": "integer", "description": "Max results (default 10)."},
            },
            "required": [],
        },
    },
    {
        "name": "search_entities",
        "description": (
            "Search off-platform entities (wallets, phones, telegram channels, "
            "domains, emails, social handles). Optionally scope to a case_id. "
            "Returns entities ordered by risk."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Value or type substring."},
                "case_id": {"type": "string", "description": "Optional case to scope to."},
                "limit": {"type": "integer", "description": "Max results (default 25)."},
            },
            "required": [],
        },
    },
    {
        "name": "search_graph",
        "description": (
            "Find suspicious clusters of accounts that share a high-value "
            "identifier (wallet or phone) — a strong coordination signal. "
            "Returns clusters with their member accounts."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "case_id": {"type": "string", "description": "Optional case context."},
                "min_accounts": {
                    "type": "integer",
                    "description": "Minimum accounts per cluster (default 2).",
                },
                "limit": {"type": "integer", "description": "Max clusters (default 10)."},
            },
            "required": [],
        },
    },
    {
        "name": "get_campaign",
        "description": (
            "Get the coordinated campaign a case is attributed to, including its "
            "category, risk, estimated reach and explanation. Returns empty when "
            "the case is not yet attributed."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "case_id": {"type": "string", "description": "The case id."},
            },
            "required": ["case_id"],
        },
    },
    {
        "name": "get_alerts",
        "description": (
            "Get alerts, optionally scoped to a case_id, newest first. Use to "
            "explain what triggered escalation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "case_id": {"type": "string", "description": "Optional case to scope to."},
                "limit": {"type": "integer", "description": "Max alerts (default 25)."},
            },
            "required": [],
        },
    },
]


# ---------------------------------------------------------------------------
# Tool dispatch — every tool is backed by a real DB query in copilot_rag.
# ---------------------------------------------------------------------------
def _dispatch_tool(name: str, tool_input: dict, db: Session, default_case_id: str | None) -> dict:
    tool_input = tool_input or {}
    try:
        if name == "search_cases":
            res = copilot_rag.search_cases(
                db,
                query=str(tool_input.get("query", "")),
                limit=int(tool_input.get("limit", 10) or 10),
            )
            return {"results": res}
        if name == "search_entities":
            res = copilot_rag.search_entities(
                db,
                query=str(tool_input.get("query", "")),
                case_id=tool_input.get("case_id") or default_case_id,
                limit=int(tool_input.get("limit", 25) or 25),
            )
            return {"results": res}
        if name == "search_graph":
            res = copilot_rag.search_graph(
                db,
                case_id=tool_input.get("case_id") or default_case_id,
                min_accounts=int(tool_input.get("min_accounts", 2) or 2),
                limit=int(tool_input.get("limit", 10) or 10),
            )
            return {"clusters": res}
        if name == "get_campaign":
            res = copilot_rag.get_campaign(
                db, case_id=str(tool_input.get("case_id") or default_case_id or "")
            )
            return {"campaign": res}
        if name == "get_alerts":
            res = copilot_rag.get_alerts(
                db,
                case_id=tool_input.get("case_id") or default_case_id,
                limit=int(tool_input.get("limit", 25) or 25),
            )
            return {"alerts": res}
    except Exception as exc:  # noqa: BLE001 - tool errors are non-fatal
        logger.info("tool %s failed: %s", name, exc)
        return {"error": f"tool '{name}' failed: {exc}"}
    return {"error": f"unknown tool '{name}'"}


def _evidence_to_prompt(chunks: list[dict]) -> str:
    """Render retrieved evidence chunks into a compact, citable block."""
    if not chunks:
        return "No seeded evidence was found for this case. Use the tools to retrieve evidence."
    lines = ["RETRIEVED EVIDENCE (cite by ref):"]
    for c in chunks[:40]:
        lines.append(f"- [{c['kind']}] ref={c['ref']} | {c['label']}: {c['text']}")
    return "\n".join(lines)


def _collect_citations(chunks: list[dict], tool_results: list[dict]) -> list[dict]:
    """Build a deduped citation list (label + ref) from evidence + tool hits."""
    seen: set[str] = set()
    citations: list[dict] = []

    def add(label: str, ref: str):
        if not ref or ref in seen:
            return
        seen.add(ref)
        citations.append({"label": label, "ref": ref})

    for c in chunks:
        add(c.get("label", ""), c.get("ref", ""))
    for tr in tool_results:
        # Tool results may carry refs on their items.
        for key in ("results", "clusters", "alerts"):
            for item in tr.get(key, []) or []:
                if isinstance(item, dict) and item.get("ref"):
                    add(
                        item.get("title")
                        or item.get("value")
                        or item.get("identifier")
                        or item.get("id", ""),
                        item["ref"],
                    )
        camp = tr.get("campaign")
        if isinstance(camp, dict) and camp.get("ref"):
            add(camp.get("name", "campaign"), camp["ref"])
    return citations


# ---------------------------------------------------------------------------
# Rule-based fallback (no ANTHROPIC_API_KEY) — grounded in DB evidence.
# ---------------------------------------------------------------------------
def _fallback_answer(message: str, case_id: str | None, db: Session) -> dict:
    record(_PROVIDER, "fallback", "ANTHROPIC_API_KEY/anthropic unavailable")
    msg = (message or "").lower().strip()
    chunks = copilot_rag.retrieve(db, case_id, query=message) if case_id else []

    citations: list[dict] = []
    if case_id:
        citations = [{"label": case_id, "ref": f"/cases/{case_id}"}]

    if not case_id:
        cases = copilot_rag.search_cases(db, query=message, limit=5)
        if cases:
            top = cases[0]
            citations = [{"label": c["id"], "ref": c["ref"]} for c in cases]
            reply = (
                f"The highest-risk matching case is {top['id']} "
                f"({top['category']}, risk {top['risk_score']}/100, {top['severity']}). "
                f"{top['summary']} Open a case to ask focused questions about its "
                f"risk score, linked entities, campaign or alerts."
            )
        else:
            reply = (
                "I'm your investigation copilot. I answer strictly from the "
                "platform's evidence. Open a case and ask why it's suspicious, to "
                "explain its risk score, list its linked entities, or summarize its "
                "campaign."
            )
        return {
            "reply": reply,
            "citations": citations,
            "suggestions": SUGGESTIONS,
            "mode": "fallback",
            "tool_trace": [],
        }

    # Case-scoped grounded answers.
    case_chunk = next((c for c in chunks if c["kind"] == "case"), None)
    entities = [c for c in chunks if c["kind"] == "entity"]
    campaign = next((c for c in chunks if c["kind"] == "campaign"), None)
    alerts = [c for c in chunks if c["kind"] == "alert"]

    if "entit" in msg or "linked" in msg or "wallet" in msg:
        for e in entities:
            citations.append({"label": e["label"], "ref": e["ref"]})
        if entities:
            listed = "; ".join(e["label"] for e in entities)
            reply = (
                f"{case_id} references {len(entities)} off-platform entities forming "
                f"the fraud funnel: {listed}. These should be enriched against "
                f"watchlists and monitored for reuse."
            )
        else:
            reply = f"No off-platform entities are currently linked to {case_id}."
    elif "campaign" in msg or "network" in msg:
        if campaign:
            citations.append({"label": campaign["label"], "ref": campaign["ref"]})
            reply = campaign["text"]
        else:
            reply = (
                f"{case_id} is not yet attributed to a coordinated campaign in the "
                f"evidence."
            )
    elif "alert" in msg or "escalat" in msg or "trigger" in msg:
        for a in alerts:
            citations.append({"label": a["label"], "ref": a["ref"]})
        if alerts:
            listed = "; ".join(a["text"] for a in alerts[:5])
            reply = f"{case_id} has {len(alerts)} alert(s): {listed}"
        else:
            reply = f"No alerts are recorded against {case_id}."
    elif case_chunk:
        reply = case_chunk["text"]
    else:
        reply = (
            f"I could not find evidence for {case_id} in the platform. It may not "
            f"exist or may have no analysis yet."
        )

    return {
        "reply": reply,
        "citations": citations,
        "suggestions": SUGGESTIONS,
        "mode": "fallback",
        "tool_trace": [],
    }


# ---------------------------------------------------------------------------
# Real Claude tool-use loop
# ---------------------------------------------------------------------------
def _run_tool_loop(message: str, case_id: str | None, db: Session) -> dict:
    chunks = copilot_rag.retrieve(db, case_id, query=message) if case_id else []
    evidence_block = _evidence_to_prompt(chunks)

    user_text = (
        f"{evidence_block}\n\n"
        f"CASE CONTEXT: {case_id or '(none — platform-level question)'}\n\n"
        f"ANALYST QUESTION: {message}"
    )
    messages: list[dict] = [{"role": "user", "content": user_text}]
    tool_results_collected: list[dict] = []
    tool_trace: list[dict] = []

    for _ in range(_MAX_TOOL_ITERATIONS):
        result = llm.complete(
            system=SYSTEM_PROMPT,
            messages=messages,
            tools=TOOLS,
        )
        if not result.get("ok"):
            # API/network failure mid-loop — degrade to the rule-based answer.
            logger.info("copilot_v2 LLM call failed: %s", result.get("reason"))
            return _fallback_answer(message, case_id, db)

        # Echo the assistant turn back verbatim (preserves tool_use blocks).
        messages.append({"role": "assistant", "content": result["content"]})

        if result.get("stop_reason") != "tool_use" or not result.get("tool_calls"):
            # Final answer.
            citations = _collect_citations(chunks, tool_results_collected)
            record(_PROVIDER, "real", f"answered with {len(tool_trace)} tool calls")
            return {
                "reply": result.get("text", "").strip()
                or "I could not produce a grounded answer from the available evidence.",
                "citations": citations,
                "suggestions": SUGGESTIONS,
                "mode": "real",
                "tool_trace": tool_trace,
            }

        # Execute every requested tool and feed results back in one user turn.
        tool_result_blocks: list[dict] = []
        for call in result["tool_calls"]:
            payload = _dispatch_tool(call["name"], call.get("input", {}), db, case_id)
            tool_results_collected.append(payload)
            tool_trace.append({"name": call["name"], "input": call.get("input", {})})
            tool_result_blocks.append(
                {
                    "type": "tool_result",
                    "tool_use_id": call["id"],
                    "content": json.dumps(payload, default=str),
                }
            )
        messages.append({"role": "user", "content": tool_result_blocks})

    # Hit the iteration cap — return whatever grounding we have.
    citations = _collect_citations(chunks, tool_results_collected)
    record(_PROVIDER, "real", "tool loop hit iteration cap")
    return {
        "reply": (
            "I gathered evidence but reached the tool-use limit before finalizing. "
            "Based on the retrieved evidence, please review the cited items."
        ),
        "citations": citations,
        "suggestions": SUGGESTIONS,
        "mode": "real",
        "tool_trace": tool_trace,
    }


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------
@router.post("/copilot/v2")
def copilot_v2(req: CopilotRequest, db: Session = Depends(get_db)):
    """Claude tool-use copilot; rule-based fallback without ANTHROPIC_API_KEY."""
    try:
        if llm.is_real():
            return _run_tool_loop(req.message, req.case_id, db)
        return _fallback_answer(req.message, req.case_id, db)
    except Exception as exc:  # noqa: BLE001 - endpoint must never 500
        logger.warning("copilot_v2 failed, degrading: %s", exc)
        try:
            return _fallback_answer(req.message, req.case_id, db)
        except Exception as exc2:  # noqa: BLE001
            return {
                "reply": "The copilot is temporarily unavailable.",
                "citations": [],
                "suggestions": SUGGESTIONS,
                "mode": "disabled",
                "reason": str(exc2),
                "tool_trace": [],
            }


@router.get("/copilot/v2/status")
def copilot_v2_status():
    """Report whether the real Claude backend is active."""
    return {
        "mode": llm.mode(),
        "model": llm.model_name() if llm.is_real() else "",
        "tools": [t["name"] for t in TOOLS],
        "has_key": bool(env("ANTHROPIC_API_KEY")),
    }

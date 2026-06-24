"""AI Copilot — investigative chat assistant (mocked, grounded in case data)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Campaign, Case, CaseEntity, Entity, Video
from app.schemas import CopilotRequest
from app.security.auth import require_role

router = APIRouter(tags=["copilot"])

SUGGESTIONS = [
    "Why is this suspicious?",
    "Summarize the campaign.",
    "Show linked entities.",
    "Explain the risk score.",
    "What are the recommended actions?",
]


@router.post("/copilot")
def copilot(
    req: CopilotRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    msg = req.message.lower().strip()
    case = db.get(Case, req.case_id) if req.case_id else None
    citations: list[dict] = []
    reply: str

    if case:
        video = db.get(Video, case.video_id)
        ent_rows = (
            db.query(Entity)
            .join(CaseEntity, CaseEntity.entity_id == Entity.id)
            .filter(CaseEntity.case_id == case.id)
            .all()
        )
        citations = [{"label": case.id, "ref": f"/cases/{case.id}"}]

        if "entit" in msg or "linked" in msg:
            if ent_rows:
                listed = "; ".join(f"{e.type}: {e.value} (risk {e.risk})" for e in ent_rows)
                reply = (
                    f"Case {case.id} references {len(ent_rows)} off-platform entities that form "
                    f"the fraud funnel: {listed}. These should be enriched against watchlists and "
                    f"monitored for reuse across other cases."
                )
            else:
                reply = f"No off-platform entities are currently linked to {case.id}."
        elif "risk score" in msg or "explain" in msg and "risk" in msg:
            b = {
                "speech": case.risk_speech, "OCR": case.risk_ocr, "visual": case.risk_visual,
                "metadata": case.risk_metadata, "network": case.risk_network,
            }
            top = max(b, key=b.get)
            reply = (
                f"The risk score for {case.id} is {case.risk_score}/100 (confidence "
                f"{case.confidence}%). It is a weighted blend of five channels — "
                f"speech {case.risk_speech}, OCR {case.risk_ocr}, visual {case.risk_visual}, "
                f"metadata {case.risk_metadata}, network {case.risk_network}. The dominant "
                f"driver is the {top} channel. Classification: {case.category} ({case.severity})."
            )
        elif "campaign" in msg or "summar" in msg:
            camp = db.get(Campaign, video.campaign_id) if video and video.campaign_id else None
            if camp:
                reply = f"{camp.explanation} Case {case.id} is one member of this network."
            else:
                reply = (
                    f"{case.summary} This case is not yet attributed to a coordinated campaign, "
                    f"though its template matches {case.category} operations."
                )
        elif "recommend" in msg or "action" in msg or "next" in msg:
            recs = "\n".join(f"• {r}" for r in (case.recommendations or []))
            reply = f"Recommended actions for {case.id}:\n{recs}"
        elif "why" in msg or "suspicious" in msg:
            reply = (
                f"{case.verdict}\n\n{case.summary}"
            )
        else:
            reply = (
                f"Regarding {case.id} ({case.category}, risk {case.risk_score}): {case.summary} "
                f"Ask me to explain the risk score, list linked entities, summarize the campaign, "
                f"or recommend next actions."
            )
    else:
        # Platform-level questions
        total_cases = db.query(Case).count()
        critical = db.query(Case).filter(Case.severity == "critical").count()
        if "campaign" in msg:
            top = db.query(Campaign).order_by(Campaign.risk.desc()).first()
            reply = (
                f"The highest-risk active network is \"{top.name}\" ({top.category}, risk {top.risk}, "
                f"reach {top.estimated_reach:,}). {top.explanation}" if top else
                "No campaigns are currently tracked."
            )
        elif "overview" in msg or "status" in msg or "summary" in msg:
            reply = (
                f"Platform status: {total_cases} active investigations, {critical} at critical "
                f"severity. The dominant threat vectors are investment fraud and illegal gambling "
                f"promotions. Open a specific case and ask me to explain its risk score or entities."
            )
        else:
            reply = (
                "I'm your investigation copilot. Open a case and ask me why it's suspicious, to "
                "explain its risk score, list its linked entities, or summarize the campaign it "
                "belongs to. I ground every answer in the platform's evidence."
            )

    return {"reply": reply, "citations": citations, "suggestions": SUGGESTIONS}

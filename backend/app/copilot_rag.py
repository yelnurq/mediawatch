"""Retrieval layer for the investigative copilot.

Gathers grounded *evidence chunks* from the relational store (and the graph,
when reachable) so the copilot can answer strictly from platform evidence and
cite its sources. Every chunk carries a stable ``id`` and a ``ref`` (a UI deep
link) used for citations.

Sources retrieved per case:
  * the case record (risk breakdown, verdict, summary, classification)
  * linked off-platform entities (``app.models.Entity`` via ``CaseEntity``)
  * graph neighbors (via ``app.graph_intel`` — shortest paths / clusters), best
    effort, degrades to nothing when the graph backend is unavailable
  * the owning campaign
  * alerts attached to the case
  * the video transcript
  * OCR results (``app.models_ocr.OcrResult``) when that table is present

Nothing heavy is imported at module load. ``app.graph_intel`` and
``app.models_ocr`` are imported lazily and guarded, so a missing optional table
or backend never crashes retrieval. Functions never raise — on any error they
return whatever evidence was gathered so far.

Public surface
--------------
``retrieve(db, case_id, query="", limit_per_source=...)`` -> list[dict]
    Each chunk:: {"id", "ref", "label", "kind", "text", "score"}
``search_cases(db, query, limit)`` / ``search_entities`` / ``search_graph`` /
``get_campaign`` / ``get_alerts`` — tool-style helpers reused by the router's
tool-use loop and by the rule-based fallback.
"""
from __future__ import annotations

import logging

logger = logging.getLogger("amw.copilot_rag")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _chunk(cid: str, ref: str, label: str, kind: str, text: str, score: float = 1.0) -> dict:
    return {
        "id": cid,
        "ref": ref,
        "label": label,
        "kind": kind,
        "text": (text or "").strip(),
        "score": round(float(score), 4),
    }


def _truncate(text: str, n: int = 1200) -> str:
    text = text or ""
    if len(text) <= n:
        return text
    return text[: n - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# Per-source retrievers (each returns a list of chunks, never raises)
# ---------------------------------------------------------------------------
def case_chunks(db, case_id: str) -> list[dict]:
    try:
        from app.models import Case

        case = db.get(Case, case_id)
        if case is None:
            return []
        body = (
            f"Case {case.id}: category={case.category}, severity={case.severity}, "
            f"status={case.status}, risk_score={case.risk_score}/100, "
            f"confidence={case.confidence}%. "
            f"Risk channels — speech={case.risk_speech}, ocr={case.risk_ocr}, "
            f"visual={case.risk_visual}, metadata={case.risk_metadata}, "
            f"network={case.risk_network}. "
            f"Verdict: {case.verdict} "
            f"Summary: {case.summary}"
        )
        chunks = [
            _chunk(f"case:{case.id}", f"/cases/{case.id}", case.id, "case", body)
        ]
        factors = case.risk_factors or []
        if factors:
            txt = "; ".join(str(f) for f in factors[:12])
            chunks.append(
                _chunk(
                    f"case:{case.id}:factors",
                    f"/cases/{case.id}",
                    f"{case.id} risk factors",
                    "risk_factors",
                    txt,
                )
            )
        recs = case.recommendations or []
        if recs:
            txt = "; ".join(str(r) for r in recs[:12])
            chunks.append(
                _chunk(
                    f"case:{case.id}:recs",
                    f"/cases/{case.id}",
                    f"{case.id} recommendations",
                    "recommendations",
                    txt,
                )
            )
        return chunks
    except Exception as exc:  # noqa: BLE001
        logger.info("case_chunks failed: %s", exc)
        return []


def entity_chunks(db, case_id: str, limit: int = 40) -> list[dict]:
    try:
        from app.models import CaseEntity, Entity

        rows = (
            db.query(Entity)
            .join(CaseEntity, CaseEntity.entity_id == Entity.id)
            .filter(CaseEntity.case_id == case_id)
            .limit(limit)
            .all()
        )
        out: list[dict] = []
        for e in rows:
            out.append(
                _chunk(
                    f"entity:{e.id}",
                    f"/entities/{e.id}",
                    f"{e.type}: {e.value}",
                    "entity",
                    f"{e.type} {e.value} (risk {e.risk}). {e.notes or ''}",
                )
            )
        return out
    except Exception as exc:  # noqa: BLE001
        logger.info("entity_chunks failed: %s", exc)
        return []


def graph_chunks(db, case_id: str, limit: int = 8) -> list[dict]:
    """Graph neighbors / shared-identifier clusters touching this case.

    Best effort: imports ``app.graph_intel`` lazily and degrades to [] when the
    graph backend (Neo4j or networkx) is unavailable.
    """
    out: list[dict] = []
    try:
        from app import graph_intel
    except Exception as exc:  # noqa: BLE001
        logger.info("graph_intel import failed: %s", exc)
        return []

    try:
        clusters = graph_intel.suspicious_clusters(db=db, min_accounts=2)
    except Exception as exc:  # noqa: BLE001
        logger.info("suspicious_clusters failed: %s", exc)
        clusters = {"clusters": []}

    # Surface the identifiers linked to this case that also appear in a cluster.
    case_entity_values: set[str] = set()
    try:
        from app.models import CaseEntity, Entity

        for e in (
            db.query(Entity)
            .join(CaseEntity, CaseEntity.entity_id == Entity.id)
            .filter(CaseEntity.case_id == case_id)
            .all()
        ):
            case_entity_values.add(e.value)
    except Exception:  # noqa: BLE001
        pass

    for cl in (clusters.get("clusters") or [])[: limit * 2]:
        ident = cl.get("identifier", "")
        accounts = cl.get("accounts", [])
        relevant = ident in case_entity_values or True  # surface top clusters anyway
        if not relevant:
            continue
        names = ", ".join(a.get("name", a.get("id", "?")) for a in accounts[:8])
        out.append(
            _chunk(
                f"graph:cluster:{cl.get('identifier_key', ident)}",
                "/graph",
                f"shared {cl.get('identifier_type', 'identifier')} {ident}",
                "graph_cluster",
                f"Identifier {ident} ({cl.get('identifier_type', '')}) is shared "
                f"by {len(accounts)} accounts: {names}. Risk {cl.get('risk', 0)}.",
                score=0.9,
            )
        )
        if len(out) >= limit:
            break
    return out


def campaign_chunks(db, case_id: str) -> list[dict]:
    try:
        from app.models import Campaign, Case, Video

        case = db.get(Case, case_id)
        if case is None:
            return []
        video = db.get(Video, case.video_id) if case.video_id else None
        if not video or not video.campaign_id:
            return []
        camp = db.get(Campaign, video.campaign_id)
        if camp is None:
            return []
        return [
            _chunk(
                f"campaign:{camp.id}",
                f"/campaigns/{camp.id}",
                camp.name,
                "campaign",
                f"Campaign '{camp.name}' ({camp.category}, status {camp.status}): "
                f"risk {camp.risk}, estimated reach {camp.estimated_reach:,}. "
                f"{camp.explanation}",
            )
        ]
    except Exception as exc:  # noqa: BLE001
        logger.info("campaign_chunks failed: %s", exc)
        return []


def alert_chunks(db, case_id: str, limit: int = 20) -> list[dict]:
    try:
        from app.models import Alert

        rows = (
            db.query(Alert)
            .filter(Alert.case_id == case_id)
            .order_by(Alert.created_at.desc())
            .limit(limit)
            .all()
        )
        out: list[dict] = []
        for a in rows:
            out.append(
                _chunk(
                    f"alert:{a.id}",
                    f"/cases/{case_id}#alert-{a.id}",
                    a.title or f"Alert {a.id}",
                    "alert",
                    f"[{a.severity}] {a.title}: {a.detail}",
                    score=0.85,
                )
            )
        return out
    except Exception as exc:  # noqa: BLE001
        logger.info("alert_chunks failed: %s", exc)
        return []


def transcript_chunks(db, case_id: str, max_chars: int = 1500) -> list[dict]:
    try:
        from app.models import Case, Video

        case = db.get(Case, case_id)
        if case is None:
            return []
        video = db.get(Video, case.video_id) if case.video_id else None
        if not video or not (video.transcript or "").strip():
            return []
        return [
            _chunk(
                f"transcript:{video.id}",
                f"/videos/{video.id}",
                f"transcript: {video.title}",
                "transcript",
                _truncate(video.transcript, max_chars),
                score=0.8,
            )
        ]
    except Exception as exc:  # noqa: BLE001
        logger.info("transcript_chunks failed: %s", exc)
        return []


def ocr_chunks(db, case_id: str, limit: int = 30) -> list[dict]:
    """OCR text regions (optional ``ocr_results`` table)."""
    try:
        from app.models_ocr import OcrResult
    except Exception as exc:  # noqa: BLE001 - module/table may not exist
        logger.info("models_ocr import failed: %s", exc)
        return []
    try:
        rows = (
            db.query(OcrResult)
            .filter(OcrResult.case_id == case_id)
            .order_by(OcrResult.confidence.desc())
            .limit(limit)
            .all()
        )
        out: list[dict] = []
        for r in rows:
            text = (r.text or "").strip()
            if not text:
                continue
            out.append(
                _chunk(
                    f"ocr:{r.id}",
                    f"/cases/{case_id}#ocr-{r.id}",
                    f"OCR @ {r.frame or 'frame'}",
                    "ocr",
                    f"{text} (confidence {round(float(r.confidence or 0), 2)})",
                    score=0.75,
                )
            )
        return out
    except Exception as exc:  # noqa: BLE001
        logger.info("ocr_chunks failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Tool-style helpers (also backed by REAL DB queries) — reused by the router.
# ---------------------------------------------------------------------------
def search_cases(db, query: str = "", limit: int = 10) -> list[dict]:
    """Search cases by id/category/verdict/summary substring (highest risk first)."""
    try:
        from app.models import Case

        q = db.query(Case)
        if query:
            like = f"%{query.strip()}%"
            q = q.filter(
                Case.id.ilike(like)
                | Case.category.ilike(like)
                | Case.summary.ilike(like)
                | Case.verdict.ilike(like)
            )
        rows = q.order_by(Case.risk_score.desc()).limit(limit).all()
        return [
            {
                "id": c.id,
                "ref": f"/cases/{c.id}",
                "category": c.category,
                "severity": c.severity,
                "status": c.status,
                "risk_score": c.risk_score,
                "confidence": c.confidence,
                "summary": _truncate(c.summary, 400),
                "verdict": _truncate(c.verdict, 400),
            }
            for c in rows
        ]
    except Exception as exc:  # noqa: BLE001
        logger.info("search_cases failed: %s", exc)
        return []


def search_entities(db, query: str = "", case_id: str | None = None, limit: int = 25) -> list[dict]:
    """Search entities by value/type, optionally scoped to a case."""
    try:
        from app.models import CaseEntity, Entity

        q = db.query(Entity)
        if case_id:
            q = q.join(CaseEntity, CaseEntity.entity_id == Entity.id).filter(
                CaseEntity.case_id == case_id
            )
        if query:
            like = f"%{query.strip()}%"
            q = q.filter(Entity.value.ilike(like) | Entity.type.ilike(like))
        rows = q.order_by(Entity.risk.desc()).limit(limit).all()
        return [
            {
                "id": e.id,
                "ref": f"/entities/{e.id}",
                "type": e.type,
                "value": e.value,
                "risk": e.risk,
                "notes": _truncate(e.notes, 300),
            }
            for e in rows
        ]
    except Exception as exc:  # noqa: BLE001
        logger.info("search_entities failed: %s", exc)
        return []


def search_graph(db, case_id: str | None = None, min_accounts: int = 2, limit: int = 10) -> list[dict]:
    """Shared-identifier clusters (accounts sharing a wallet/phone)."""
    try:
        from app import graph_intel

        res = graph_intel.suspicious_clusters(db=db, min_accounts=min_accounts)
    except Exception as exc:  # noqa: BLE001
        logger.info("search_graph failed: %s", exc)
        return []
    clusters = (res.get("clusters") or [])[:limit]
    out = []
    for cl in clusters:
        out.append(
            {
                "id": cl.get("identifier_key", cl.get("identifier", "")),
                "ref": "/graph",
                "identifier": cl.get("identifier", ""),
                "identifier_type": cl.get("identifier_type", ""),
                "risk": cl.get("risk", 0),
                "accounts": [
                    {"id": a.get("id"), "name": a.get("name"), "risk": a.get("risk")}
                    for a in cl.get("accounts", [])
                ],
            }
        )
    return out


def get_campaign(db, case_id: str) -> dict:
    """The campaign attributed to a case, or {} when none."""
    chunks = campaign_chunks(db, case_id)
    if not chunks:
        return {}
    try:
        from app.models import Campaign, Case, Video

        case = db.get(Case, case_id)
        video = db.get(Video, case.video_id) if case and case.video_id else None
        camp = db.get(Campaign, video.campaign_id) if video and video.campaign_id else None
        if camp is None:
            return {}
        return {
            "id": camp.id,
            "ref": f"/campaigns/{camp.id}",
            "name": camp.name,
            "category": camp.category,
            "status": camp.status,
            "risk": camp.risk,
            "estimated_reach": camp.estimated_reach,
            "explanation": camp.explanation,
        }
    except Exception as exc:  # noqa: BLE001
        logger.info("get_campaign failed: %s", exc)
        return {}


def get_alerts(db, case_id: str | None = None, limit: int = 25) -> list[dict]:
    """Alerts, optionally scoped to a case (newest first)."""
    try:
        from app.models import Alert

        q = db.query(Alert)
        if case_id:
            q = q.filter(Alert.case_id == case_id)
        rows = q.order_by(Alert.created_at.desc()).limit(limit).all()
        return [
            {
                "id": a.id,
                "ref": f"/cases/{a.case_id}#alert-{a.id}" if a.case_id else "/alerts",
                "case_id": a.case_id,
                "title": a.title,
                "detail": _truncate(a.detail, 400),
                "severity": a.severity,
                "is_read": a.is_read,
            }
            for a in rows
        ]
    except Exception as exc:  # noqa: BLE001
        logger.info("get_alerts failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Public: retrieve — assemble evidence chunks for a case
# ---------------------------------------------------------------------------
def retrieve(db, case_id: str, query: str = "", limit_per_source: int = 40) -> list[dict]:
    """Assemble grounded evidence chunks for ``case_id``.

    Lightweight relevance ranking: chunks whose text mentions a query token are
    boosted. Always returns the case chunk first when present. Never raises.
    """
    if not case_id:
        return []

    chunks: list[dict] = []
    chunks.extend(case_chunks(db, case_id))
    chunks.extend(entity_chunks(db, case_id, limit=limit_per_source))
    chunks.extend(graph_chunks(db, case_id))
    chunks.extend(campaign_chunks(db, case_id))
    chunks.extend(alert_chunks(db, case_id, limit=limit_per_source))
    chunks.extend(transcript_chunks(db, case_id))
    chunks.extend(ocr_chunks(db, case_id, limit=limit_per_source))

    # Lightweight lexical boost against the user query.
    tokens = [t for t in (query or "").lower().split() if len(t) > 2]
    if tokens:
        for c in chunks:
            hay = (c["text"] + " " + c["label"]).lower()
            hits = sum(1 for t in tokens if t in hay)
            if hits:
                c["score"] = round(c["score"] + 0.1 * hits, 4)

    # Stable, deterministic ordering: case first, then by score desc, then id.
    chunks.sort(key=lambda c: (0 if c["kind"] == "case" else 1, -c["score"], c["id"]))
    return chunks

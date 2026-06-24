"""Similar-cases engine: OpenAI embeddings with a deterministic heuristic fallback.

Strategy
--------
1. Build a textual "document" per case (category + summary + transcript +
   linked entity values + risk factors).
2. When an OpenAI key is present, embed documents via ``openai_llm.embed`` and
   persist the vectors in ``case_embeddings``. Similarity = cosine distance.
3. When no key is present (the default in this environment), fall back to a
   fully deterministic similarity computed from shared entities, shared
   category and risk-score proximity. Results are persisted into the existing
   ``CaseRelation`` table so the related-cases panel stays populated.

Every function is defensive: it degrades gracefully and never raises to the
request path. All user-facing strings are Russian.
"""
from __future__ import annotations

import logging
import math

from sqlalchemy.orm import Session

from app.models import Case, CaseEntity, CaseRelation, Entity, Video
from app.models_intel import CaseEmbedding
from app.providers import openai_llm

logger = logging.getLogger("amw.intel_embeddings")

TOP_K = 6
_DOC_MAX = 6000  # cap document length sent to the embedder


# ---------------------------------------------------------------------------
# Document construction
# ---------------------------------------------------------------------------
def _entity_values(db: Session, case_id: str) -> list[str]:
    try:
        rows = (
            db.query(Entity)
            .join(CaseEntity, CaseEntity.entity_id == Entity.id)
            .filter(CaseEntity.case_id == case_id)
            .all()
        )
        return [e.value for e in rows if e.value]
    except Exception as exc:  # noqa: BLE001
        logger.warning("entity values failed for %s: %s", case_id, exc)
        return []


def _transcript(video: Video | None) -> str:
    if not video:
        return ""
    parts: list[str] = []
    for attr in ("transcript", "transcription", "speech_text", "text"):
        val = getattr(video, attr, None)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())
            break
    title = getattr(video, "title", None)
    if isinstance(title, str) and title.strip():
        parts.append(title.strip())
    return " ".join(parts)


def build_document(db: Session, case: Case) -> str:
    """Concatenate the salient text of a case into a single embedding document."""
    video = db.get(Video, case.video_id) if case.video_id else None
    chunks: list[str] = []
    if case.category:
        chunks.append(f"Категория: {case.category}")
    if case.summary:
        chunks.append(f"Резюме: {case.summary}")
    transcript = _transcript(video)
    if transcript:
        chunks.append(f"Транскрипт: {transcript}")
    entities = _entity_values(db, case.id)
    if entities:
        chunks.append("Сущности: " + ", ".join(entities))
    factors = case.risk_factors or []
    if isinstance(factors, list) and factors:
        labels = []
        for f in factors:
            if isinstance(f, dict):
                labels.append(str(f.get("label") or f.get("factor") or f.get("name") or ""))
            else:
                labels.append(str(f))
        labels = [x for x in labels if x]
        if labels:
            chunks.append("Факторы риска: " + ", ".join(labels))
    doc = "\n".join(chunks).strip()
    return doc[:_DOC_MAX] if doc else (case.category or case.id)


# ---------------------------------------------------------------------------
# Vector math
# ---------------------------------------------------------------------------
def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


# ---------------------------------------------------------------------------
# Embedding persistence
# ---------------------------------------------------------------------------
def build_embeddings(db: Session, *, force: bool = False) -> dict:
    """Compute and persist embeddings for all cases lacking one.

    Returns a small status dict. When ``force`` is true all embeddings are
    recomputed. If OpenAI is unavailable this is a no-op (engine='heuristic').
    """
    if not openai_llm.available():
        return {"engine": "heuristic", "built": 0, "skipped": 0, "mode": "fallback"}

    cases = db.query(Case).all()
    existing: dict[str, CaseEmbedding] = {
        e.case_id: e for e in db.query(CaseEmbedding).all()
    }

    pending: list[Case] = []
    for c in cases:
        if force or c.id not in existing:
            pending.append(c)

    if not pending:
        return {"engine": "openai-embeddings", "built": 0, "skipped": len(cases), "mode": "real"}

    built = 0
    # Batch to keep request sizes reasonable.
    batch_size = 64
    for start in range(0, len(pending), batch_size):
        batch = pending[start : start + batch_size]
        docs = [build_document(db, c) for c in batch]
        result = openai_llm.embed(docs)
        vectors = result.get("vectors")
        if not vectors or result.get("mode") != "real":
            logger.warning("embedding batch returned no vectors; aborting build")
            break
        model = openai_llm._embed_model()  # noqa: SLF001 — internal helper, stable
        for case, vec in zip(batch, vectors):
            row = existing.get(case.id)
            if row is None:
                row = CaseEmbedding(case_id=case.id)
                db.add(row)
                existing[case.id] = row
            row.vector = list(vec)
            row.model = model
            row.dim = len(vec)
            built += 1
    try:
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("embedding commit failed: %s", exc)
    return {
        "engine": "openai-embeddings",
        "built": built,
        "skipped": len(cases) - built,
        "mode": "real",
    }


# ---------------------------------------------------------------------------
# Similarity: embeddings path
# ---------------------------------------------------------------------------
def _similar_by_embeddings(db: Session, case: Case) -> list[dict] | None:
    """Return top-K similar cases via cosine of embeddings, or None if unavailable."""
    if not openai_llm.available():
        return None

    target = (
        db.query(CaseEmbedding).filter(CaseEmbedding.case_id == case.id).first()
    )
    if target is None:
        # Lazily build the target embedding only.
        doc = build_document(db, case)
        res = openai_llm.embed([doc])
        vecs = res.get("vectors")
        if not vecs or res.get("mode") != "real":
            return None
        target = CaseEmbedding(
            case_id=case.id,
            vector=list(vecs[0]),
            model=openai_llm._embed_model(),  # noqa: SLF001
            dim=len(vecs[0]),
        )
        db.add(target)
        try:
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()

    tv = target.vector or []
    if not tv:
        return None

    others = (
        db.query(CaseEmbedding).filter(CaseEmbedding.case_id != case.id).all()
    )
    scored: list[tuple[float, str]] = []
    for o in others:
        sim = cosine(tv, o.vector or [])
        if sim > 0.0:
            scored.append((sim, o.case_id))
    if not scored:
        return None

    scored.sort(key=lambda t: t[0], reverse=True)
    top = scored[:TOP_K]
    items: list[dict] = []
    for sim, cid in top:
        oc = db.get(Case, cid)
        if not oc:
            continue
        items.append(
            {
                "case_id": oc.id,
                "title": _case_title(db, oc),
                "category": oc.category,
                "risk_score": round(float(oc.risk_score or 0.0), 1),
                "similarity": round(float(sim), 4),
                "reason": _embedding_reason(case, oc, sim),
            }
        )
    return items or None


def _embedding_reason(a: Case, b: Case, sim: float) -> str:
    pct = round(sim * 100)
    if a.category and a.category == b.category:
        return f"Семантическое сходство {pct}% — та же категория «{b.category}»."
    return f"Семантическое сходство {pct}% по содержанию дела."


# ---------------------------------------------------------------------------
# Similarity: heuristic fallback path
# ---------------------------------------------------------------------------
def _entity_id_set(db: Session, case_id: str) -> set[str]:
    try:
        rows = db.query(CaseEntity.entity_id).filter(
            CaseEntity.case_id == case_id
        ).all()
        return {r[0] for r in rows if r[0]}
    except Exception:  # noqa: BLE001
        return set()


def _case_title(db: Session, case: Case) -> str:
    video = db.get(Video, case.video_id) if case.video_id else None
    if video:
        title = getattr(video, "title", None)
        if isinstance(title, str) and title.strip():
            return title.strip()
    if case.summary:
        return case.summary[:80]
    return f"Дело {case.id}"


def _heuristic_score(
    a: Case, a_ents: set[str], b: Case, b_ents: set[str]
) -> tuple[float, str]:
    """Weighted deterministic similarity in [0,1] plus a Russian reason."""
    reasons: list[str] = []
    score = 0.0

    # Shared entities (Jaccard) — strongest signal of a shared scheme.
    if a_ents or b_ents:
        inter = len(a_ents & b_ents)
        union = len(a_ents | b_ents) or 1
        jacc = inter / union
        if inter:
            score += 0.55 * jacc
            reasons.append(f"{inter} общих сущностей (счета/каналы/кошельки)")

    # Same category.
    if a.category and a.category == b.category:
        score += 0.30
        reasons.append(f"одинаковая категория «{a.category}»")

    # Risk proximity.
    diff = abs(float(a.risk_score or 0.0) - float(b.risk_score or 0.0))
    prox = max(0.0, 1.0 - diff / 100.0)
    score += 0.15 * prox
    if prox > 0.8:
        reasons.append("близкий уровень риска")

    score = max(0.0, min(1.0, score))
    reason = "Совпадение: " + ", ".join(reasons) + "." if reasons else (
        "Слабое сходство по профилю риска."
    )
    return score, reason


def _similar_heuristic(db: Session, case: Case) -> list[dict]:
    a_ents = _entity_id_set(db, case.id)
    others = db.query(Case).filter(Case.id != case.id).all()
    scored: list[tuple[float, Case, str]] = []
    for o in others:
        o_ents = _entity_id_set(db, o.id)
        s, reason = _heuristic_score(case, a_ents, o, o_ents)
        if s > 0.0:
            scored.append((s, o, reason))
    scored.sort(key=lambda t: t[0], reverse=True)
    top = scored[:TOP_K]

    items: list[dict] = []
    for s, o, reason in top:
        items.append(
            {
                "case_id": o.id,
                "title": _case_title(db, o),
                "category": o.category,
                "risk_score": round(float(o.risk_score or 0.0), 1),
                "similarity": round(float(s), 4),
                "reason": reason,
            }
        )

    _persist_relations(db, case.id, items)
    return items


def _persist_relations(db: Session, case_id: str, items: list[dict]) -> None:
    """Mirror heuristic results into CaseRelation (additive, idempotent)."""
    try:
        db.query(CaseRelation).filter(CaseRelation.case_id == case_id).delete()
        for it in items:
            db.add(
                CaseRelation(
                    case_id=case_id,
                    related_case_id=it["case_id"],
                    similarity=float(it["similarity"]),
                    reason=it["reason"][:255],
                )
            )
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("persist relations failed for %s: %s", case_id, exc)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def similar_cases(db: Session, case: Case) -> dict:
    """Return {items, engine}. Tries embeddings, falls back to heuristic."""
    try:
        if openai_llm.available():
            items = _similar_by_embeddings(db, case)
            if items:
                return {"items": items, "engine": "openai-embeddings"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("embedding similarity failed for %s: %s", case.id, exc)

    try:
        items = _similar_heuristic(db, case)
    except Exception as exc:  # noqa: BLE001
        logger.warning("heuristic similarity failed for %s: %s", case.id, exc)
        items = []
    return {"items": items, "engine": "heuristic"}

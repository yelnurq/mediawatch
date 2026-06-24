"""Face similarity search.

``POST /faces/search`` accepts either a raw ``embedding`` vector or a
``case_id`` (whose stored face embeddings are used as the query) and returns
the cosine-most-similar faces stored in the ``faces`` table, computed with
numpy.

The face-detection capability is optional. Search itself only needs numpy +
the DB, so it works as long as embeddings have been persisted. If numpy is
unavailable, the endpoint returns a graceful ``{status: disabled}`` payload
(HTTP 200) rather than crashing.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.capabilities import has_module
from app.database import get_db

logger = logging.getLogger("amw.routers.faces")

router = APIRouter(tags=["faces"])


class FaceSearchRequest(BaseModel):
    embedding: list[float] | None = Field(
        default=None, description="Query face embedding vector."
    )
    case_id: str | None = Field(
        default=None, description="Use stored face embeddings of this case as query."
    )
    top_k: int = Field(default=10, ge=1, le=200)
    min_similarity: float = Field(default=0.0, ge=-1.0, le=1.0)


def _cosine_matrix(query, matrix):
    """Cosine similarity of a 1-D query vector against rows of `matrix`."""
    import numpy as np  # local import; numpy guaranteed by ge guard upstream

    q = np.asarray(query, dtype="float64")
    m = np.asarray(matrix, dtype="float64")
    qn = np.linalg.norm(q)
    mn = np.linalg.norm(m, axis=1)
    denom = qn * mn
    # Avoid division by zero -> similarity 0 for degenerate rows.
    sims = np.zeros(m.shape[0], dtype="float64")
    nonzero = denom > 1e-12
    sims[nonzero] = (m[nonzero] @ q) / denom[nonzero]
    return sims


@router.post("/faces/search")
def search_faces(payload: FaceSearchRequest, db: Session = Depends(get_db)):
    if not has_module("numpy"):
        return {
            "status": "disabled",
            "reason": "numpy not installed",
            "results": [],
        }

    # Resolve the query embedding.
    query = payload.embedding
    from app.models_detection import FaceRecord

    if query is None:
        if not payload.case_id:
            return {
                "status": "error",
                "reason": "provide either 'embedding' or 'case_id'",
                "results": [],
            }
        case_faces = (
            db.query(FaceRecord)
            .filter(FaceRecord.case_id == payload.case_id)
            .all()
        )
        embs = [f.embedding for f in case_faces if f.embedding]
        if not embs:
            return {
                "status": "ok",
                "reason": "no face embeddings stored for case",
                "query": {"case_id": payload.case_id},
                "results": [],
            }
        # Average the case's faces into a single centroid query.
        import numpy as np

        query = np.mean(np.asarray(embs, dtype="float64"), axis=0).tolist()
        exclude_case = payload.case_id
    else:
        exclude_case = None

    if not query:
        return {
            "status": "error",
            "reason": "empty query embedding",
            "results": [],
        }

    rows = db.query(FaceRecord).all()
    candidates = [
        r
        for r in rows
        if r.embedding
        and len(r.embedding) == len(query)
        and r.case_id != exclude_case
    ]
    if not candidates:
        return {
            "status": "ok",
            "reason": "no comparable faces in store",
            "results": [],
        }

    matrix = [r.embedding for r in candidates]
    sims = _cosine_matrix(query, matrix)

    scored = []
    for r, s in zip(candidates, sims):
        sim = float(s)
        if sim < payload.min_similarity:
            continue
        scored.append(
            {
                "face_id": r.id,
                "case_id": r.case_id,
                "similarity": round(sim, 6),
                "det_score": r.det_score,
                "bbox": r.bbox,
            }
        )
    scored.sort(key=lambda d: d["similarity"], reverse=True)
    return {
        "status": "ok",
        "count": len(scored[: payload.top_k]),
        "results": scored[: payload.top_k],
    }

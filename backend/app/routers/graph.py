"""Investigation Graph (Postgres-derived, Neo4j-synced)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.graph_builder import build_graph, watchlist_stats
from app.neo4j_client import is_available

router = APIRouter(tags=["graph"])


@router.get("/graph")
def investigation_graph(
    db: Session = Depends(get_db),
    limit: int = Query(60, ge=1, le=400),
    case_id: str | None = None,
):
    # Surface the full watchlist roster only on the unfiltered graph; a case-scoped
    # view keeps just the influencers actually linked to that case.
    nodes, edges = build_graph(
        limit=limit, db=db, case_id=case_id, include_watchlist=(case_id is None)
    )
    return {
        "nodes": [n.model_dump() for n in nodes],
        "edges": [e.model_dump() for e in edges],
        "neo4j_synced": is_available(),
        "influencer_stats": watchlist_stats(db),
    }

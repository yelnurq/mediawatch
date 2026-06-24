"""Admin / operations endpoints — seed control & data stats.

Lets you (re)populate the demo dataset and inspect row counts without a rebuild:

    GET  /api/admin/stats           current row counts
    POST /api/admin/reseed          wipe + regenerate the full dataset
    POST /api/admin/reseed?force=0  seed only if the database is empty
    POST /api/admin/sync-graph      push the investigation graph into Neo4j
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.seed import seed, stats
from app.security.auth import require_role

logger = logging.getLogger("amw.admin")
router = APIRouter(tags=["admin"])


@router.get("/admin/stats")
def admin_stats():
    return stats()


@router.post("/admin/reseed")
def admin_reseed(force: bool = True, user: dict = Depends(require_role("admin"))):
    """Regenerate the deterministic demo dataset (force=true wipes first)."""
    return seed(force=force)


@router.post("/admin/sync-graph")
def admin_sync_graph(db: Session = Depends(get_db), user: dict = Depends(require_role("admin"))):
    from app.graph_builder import build_graph
    from app.neo4j_client import sync_graph

    nodes, edges = build_graph(limit=400)
    synced = sync_graph([n.model_dump() for n in nodes], [e.model_dump() for e in edges])
    # §11 — пересчёт сетевого риска из обновлённого графа.
    net = {}
    try:
        from app.risk_network import recompute_all

        net = recompute_all(db)
    except Exception as exc:  # noqa: BLE001
        logger.warning("network recompute in sync-graph skipped: %s", exc)
    return {"synced": synced, "nodes": len(nodes), "edges": len(edges), "network_risk": net}

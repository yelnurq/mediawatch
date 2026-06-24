"""Graph-intelligence API.

Exposes typed-graph analytics built on top of ``app.graph_intel``: shortest
path, community detection (Louvain), centrality (PageRank), suspicious clusters
(accounts sharing wallets / phones), and a rebuild endpoint that re-projects the
relational store into the typed Neo4j graph.

Every endpoint degrades gracefully: when no graph backend is available it
returns a JSON body with ``status: disabled`` rather than raising a 500.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import graph_intel
from app.database import get_db
from app.security.auth import require_role

logger = logging.getLogger("amw.routers.graph_intel")

router = APIRouter(tags=["graph-intel"])


def _maybe_503(payload: dict) -> JSONResponse | dict:
    """Return 503 (with a JSON body) for a disabled capability, else the dict."""
    if isinstance(payload, dict) and payload.get("status") == "disabled":
        return JSONResponse(status_code=503, content=payload)
    return payload


@router.get("/graph/shortest-path")
def graph_shortest_path(
    source: str = Query(..., description="Source node key, e.g. Account:acc1"),
    target: str = Query(..., description="Target node key, e.g. Wallet:ent9"),
    db: Session = Depends(get_db),
):
    try:
        result = graph_intel.shortest_path(source, target, db=db)
    except Exception as exc:  # noqa: BLE001 - never 500
        logger.warning("shortest_path endpoint failed: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"status": "disabled", "reason": str(exc)},
        )
    return _maybe_503(result)


@router.get("/graph/communities")
def graph_communities(db: Session = Depends(get_db)):
    try:
        result = graph_intel.communities(db=db)
    except Exception as exc:  # noqa: BLE001
        logger.warning("communities endpoint failed: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"status": "disabled", "reason": str(exc)},
        )
    return _maybe_503(result)


@router.get("/graph/centrality")
def graph_centrality(
    top: int = Query(25, ge=1, le=500),
    db: Session = Depends(get_db),
):
    try:
        result = graph_intel.centrality(db=db, top=top)
    except Exception as exc:  # noqa: BLE001
        logger.warning("centrality endpoint failed: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"status": "disabled", "reason": str(exc)},
        )
    return _maybe_503(result)


@router.get("/graph/clusters")
def graph_clusters(
    min_accounts: int = Query(2, ge=2, le=50),
    db: Session = Depends(get_db),
):
    try:
        result = graph_intel.suspicious_clusters(db=db, min_accounts=min_accounts)
    except Exception as exc:  # noqa: BLE001
        logger.warning("clusters endpoint failed: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"status": "disabled", "reason": str(exc)},
        )
    return _maybe_503(result)


@router.post("/graph/rebuild")
def graph_rebuild(
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("admin")),
):
    try:
        result = graph_intel.build_typed_graph(db)
    except Exception as exc:  # noqa: BLE001
        logger.warning("rebuild endpoint failed: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"status": "disabled", "reason": str(exc)},
        )
    if isinstance(result, dict) and result.get("status") == "error":
        return JSONResponse(status_code=503, content=result)
    return result

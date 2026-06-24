"""Build the investigation graph (nodes + edges) from the relational store.

Postgres is the source of truth; the same payload is optionally synced to Neo4j.

Node types: account, video, case, <entity-subtype> (telegram/website/wallet/…),
and ``influencer`` — watchlist Accounts (major KZ creators) whose reach and
fraud-promotion links AFM tracks. Influencer→case edges are derived from the
persisted ``influencer_link`` ActivityEvents written by ``create_video_case``.
"""
from __future__ import annotations

import math

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Account, ActivityEvent, Case, CaseEntity, Entity, Video
from app.schemas import GraphEdge, GraphNode


def _influencer_meta(acc: Account, connected: bool) -> dict:
    """Render meta for an influencer node: reach-based size + risk-based colour."""
    followers = int(acc.followers or 0)
    risk = float(acc.avg_risk or 0.0)
    color = "red" if risk > 60 else "orange" if risk >= 40 else "gold"
    return {
        "platform": acc.platform,
        "followers": followers,
        "status": acc.status,
        "account_type": acc.account_type,
        "notes": acc.notes or "",
        "is_connected": connected,
        "size": round(math.log10(max(followers, 10)) * 8, 1),  # ∝ audience reach
        "color": color,
    }


def build_graph(
    *,
    limit: int = 250,
    db: Session | None = None,
    case_id: str | None = None,
    include_watchlist: bool = False,
) -> tuple[list[GraphNode], list[GraphEdge]]:
    owns_session = db is None
    db = db or SessionLocal()
    try:
        nodes: dict[str, GraphNode] = {}
        edges: list[GraphEdge] = []
        edge_seen: set[tuple[str, str]] = set()

        def add_node(nid, ntype, label, risk=0.0, meta=None):
            if nid not in nodes:
                nodes[nid] = GraphNode(
                    id=nid, type=ntype, label=label, risk=round(risk or 0.0, 1), meta=meta or {}
                )
            return nodes[nid]

        def add_edge(src, dst, label):
            key = (src, dst)
            if key in edge_seen:
                return
            edge_seen.add(key)
            edges.append(GraphEdge(id=f"e{len(edges)}", source=src, target=dst, label=label))

        case_q = db.query(Case)
        if case_id:
            case_q = case_q.filter(Case.id == case_id)
        cases = case_q.order_by(Case.risk_score.desc()).limit(limit).all()
        case_ids = {c.id for c in cases}

        for case in cases:
            video = db.get(Video, case.video_id)
            account = db.get(Account, video.account_id) if video else None

            add_node(f"case:{case.id}", "case", case.id, case.risk_score,
                     {"category": case.category, "status": case.status})
            if video:
                add_node(f"video:{video.id}", "video", video.title[:32], case.risk_score,
                         {"views": video.views, "platform": video.platform})
                add_edge(f"video:{video.id}", f"case:{case.id}", "generated")
            if account:
                # A watchlist author renders as an influencer node (not a plain account).
                if getattr(account, "status", "active") == "watchlist":
                    add_node(f"account:{account.id}", "influencer", account.username,
                             account.avg_risk, _influencer_meta(account, True))
                else:
                    add_node(f"account:{account.id}", "account", account.username, account.avg_risk,
                             {"platform": account.platform, "followers": account.followers})
                if video:
                    add_edge(f"account:{account.id}", f"video:{video.id}", "posted")

            links = (
                db.query(CaseEntity, Entity)
                .join(Entity, Entity.id == CaseEntity.entity_id)
                .filter(CaseEntity.case_id == case.id)
                .all()
            )
            for _, ent in links:
                add_node(f"entity:{ent.id}", ent.type, ent.value, ent.risk, {"etype": ent.type})
                add_edge(f"case:{case.id}", f"entity:{ent.id}", "references")

        # Influencer → case promotion edges (incl. mentions), from persisted links.
        link_events = (
            db.query(ActivityEvent)
            .filter(ActivityEvent.kind == "influencer_link")
            .order_by(ActivityEvent.created_at.desc())
            .limit(2000)
            .all()
        )
        for ev in link_events:
            if ev.case_id not in case_ids:
                continue
            meta = ev.meta or {}
            acc_id = meta.get("account_id")
            if not acc_id:
                continue
            inf = db.get(Account, acc_id)
            if inf is None:
                continue
            nid = f"account:{inf.id}"
            add_node(nid, "influencer", inf.username, inf.avg_risk, _influencer_meta(inf, True))
            add_edge(nid, f"case:{ev.case_id}", meta.get("relation_type", "influencer_promoted"))

        # Full graph view: surface ALL watchlist influencers, even unconnected ones,
        # so the analyst sees the complete monitoring roster as isolated "watch"
        # nodes. Skipped for case-scoped graphs/reports to keep them focused.
        if include_watchlist and not case_id:
            for inf in db.query(Account).filter(Account.status == "watchlist").all():
                add_node(f"account:{inf.id}", "influencer", inf.username, inf.avg_risk,
                         _influencer_meta(inf, False))

        # Patch is_connected now that every edge exists.
        connected = {e.source for e in edges} | {e.target for e in edges}
        for nid, node in nodes.items():
            if node.type == "influencer":
                node.meta["is_connected"] = nid in connected

        return list(nodes.values()), edges
    finally:
        if owns_session:
            db.close()


def watchlist_stats(db: Session) -> dict:
    """Aggregate metrics for the influencer watchlist (surfaced on the graph API)."""
    try:
        watch = db.query(Account).filter(Account.status == "watchlist").all()
    except Exception:  # noqa: BLE001
        return {"total_watchlist": 0, "connected_to_fraud": 0, "total_reach": 0, "high_risk": 0}

    # An influencer counts as "connected to fraud" once any content links them
    # (an influencer_link ActivityEvent references their account id).
    linked_ids: set[str] = set()
    try:
        for ev in db.query(ActivityEvent).filter(ActivityEvent.kind == "influencer_link").all():
            aid = (ev.meta or {}).get("account_id")
            if aid:
                linked_ids.add(aid)
    except Exception:  # noqa: BLE001
        pass

    return {
        "total_watchlist": len(watch),
        "connected_to_fraud": sum(1 for a in watch if a.id in linked_ids),
        "total_reach": sum(int(a.followers or 0) for a in watch),
        "high_risk": sum(1 for a in watch if (a.avg_risk or 0) > 60),
    }

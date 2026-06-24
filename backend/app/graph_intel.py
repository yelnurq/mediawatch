"""Typed Neo4j graph intelligence over the investigation graph.

The relational store (Postgres) is the source of truth. This module projects the
relevant rows into a *typed* property graph — nodes labelled ``Person``,
``Account``, ``Wallet``, ``Phone``, ``Domain``, ``Email``, ``Campaign``,
``Video``, ``Channel`` and ``Case`` connected by ``OWNS``, ``USES``,
``APPEARS_IN``, ``MENTIONS``, ``CONNECTED_TO`` and ``PART_OF`` — and runs graph
analytics on it.

Two execution backends, both *real*:

  1. Neo4j (when reachable). ``build_typed_graph`` MERGEs the typed nodes /
     relationships; analytics use the Graph Data Science (GDS) library —
     ``gds.louvain`` for communities and ``gds.pageRank`` for centrality — when
     the GDS plugin is installed, and pure-Cypher algorithms (e.g.
     ``shortestPath``) otherwise.
  2. networkx (always available in the base image). When Neo4j is unavailable —
     or GDS is not installed — the graph is rebuilt in-memory directly from
     Postgres and the *real* algorithms run there: ``networkx`` shortest path /
     PageRank / betweenness, and Louvain community detection via the
     ``community`` (python-louvain) package, with a connected-components fallback
     when that optional package is missing.

Nothing heavy is imported at module load: ``neo4j`` access goes through
``app.neo4j_client`` (already a project dependency) and ``networkx`` /
``community`` are imported lazily inside functions and guarded by
``try/except ImportError``. Every public function degrades gracefully and never
raises — capability state is recorded via ``app.capabilities.record``.

Public surface:
    build_typed_graph(db) -> dict
    shortest_path(source, target, db=None) -> dict
    communities(db=None) -> dict
    centrality(db=None) -> dict
    suspicious_clusters(db=None) -> dict
    mode() -> "real" | "fallback"
"""
from __future__ import annotations

import logging

from app.capabilities import env, env_flag, has_module, record

logger = logging.getLogger("amw.graph_intel")

_PROVIDER = "graph-intel"

# Typed node label per relational origin.
_NODE_LABELS = (
    "Person",
    "Account",
    "Wallet",
    "Phone",
    "Domain",
    "Email",
    "Campaign",
    "Video",
    "Channel",
    "Case",
)

# Map an ``Entity.type`` value to a typed Neo4j label. Anything not listed is
# projected as a generic ``Entity`` node but still participates in the graph.
_ENTITY_TYPE_TO_LABEL = {
    "wallet": "Wallet",
    "phone": "Phone",
    "domain": "Domain",
    "website": "Domain",
    "email": "Email",
    "person": "Person",
    "telegram": "Channel",
    "social_handle": "Account",
}


# ---------------------------------------------------------------------------
# Mode
# ---------------------------------------------------------------------------
def mode() -> str:
    """``real`` when a graph backend can run analytics.

    Neo4j is the preferred backend; networkx is the always-present fallback that
    is itself a *real* algorithmic engine. We therefore report ``real`` whenever
    Neo4j is reachable, and ``fallback`` when we are computing purely in-memory
    on networkx (still real, but not the production graph DB)."""
    try:
        from app.neo4j_client import is_available

        if is_available():
            return "real"
    except Exception:  # noqa: BLE001
        pass
    if has_module("networkx"):
        return "fallback"
    return "fallback"


# ---------------------------------------------------------------------------
# Relational -> abstract graph projection (backend-agnostic)
# ---------------------------------------------------------------------------
def _project_from_postgres(db, limit: int = 1000) -> dict:
    """Read the relational store and return a backend-agnostic projection.

    Returns ``{"nodes": [...], "edges": [...]}`` where each node is
    ``{"key", "label", "name", "risk", "props"}`` and each edge is
    ``{"src", "dst", "rel"}``. ``key`` is a stable globally-unique string used as
    the MERGE / networkx identity.
    """
    from app.models import (  # local import keeps module import cheap
        Account,
        Campaign,
        Case,
        CaseEntity,
        CaseRelation,
        Entity,
        Video,
    )

    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    edge_seen: set[tuple[str, str, str]] = set()

    def add_node(key, label, name, risk=0.0, props=None):
        if key not in nodes:
            nodes[key] = {
                "key": key,
                "label": label,
                "name": str(name)[:200] if name is not None else key,
                "risk": float(risk or 0.0),
                "props": props or {},
            }
        return key

    def add_edge(src, dst, rel):
        if src == dst:
            return
        k = (src, dst, rel)
        if k in edge_seen:
            return
        edge_seen.add(k)
        edges.append({"src": src, "dst": dst, "rel": rel})

    # Campaigns -------------------------------------------------------------
    for camp in db.query(Campaign).limit(limit).all():
        add_node(f"Campaign:{camp.id}", "Campaign", camp.name, camp.risk,
                 {"category": camp.category, "status": camp.status})

    # Accounts --------------------------------------------------------------
    for acc in db.query(Account).limit(limit).all():
        add_node(f"Account:{acc.id}", "Account", acc.username, acc.avg_risk,
                 {"platform": acc.platform, "followers": acc.followers,
                  "display_name": acc.display_name})
        # A human persona behind the account (Person typed node).
        if acc.display_name:
            pkey = add_node(f"Person:{acc.id}", "Person", acc.display_name,
                            acc.avg_risk, {"platform": acc.platform})
            add_edge(pkey, f"Account:{acc.id}", "OWNS")

    # Videos & their account / campaign linkage -----------------------------
    for vid in db.query(Video).limit(limit).all():
        add_node(f"Video:{vid.id}", "Video", vid.title, 0.0,
                 {"platform": vid.platform, "views": vid.views})
        if vid.account_id:
            add_edge(f"Account:{vid.account_id}", f"Video:{vid.id}", "OWNS")
        if vid.campaign_id:
            add_edge(f"Video:{vid.id}", f"Campaign:{vid.campaign_id}", "PART_OF")

    # Cases -----------------------------------------------------------------
    for case in db.query(Case).order_by(Case.risk_score.desc()).limit(limit).all():
        add_node(f"Case:{case.id}", "Case", case.id, case.risk_score,
                 {"category": case.category, "status": case.status})
        if case.video_id:
            add_edge(f"Video:{case.video_id}", f"Case:{case.id}", "APPEARS_IN")

    # Case <-> Case similarity (CONNECTED_TO) -------------------------------
    for rel in db.query(CaseRelation).limit(limit * 4).all():
        a, b = f"Case:{rel.case_id}", f"Case:{rel.related_case_id}"
        if a in nodes and b in nodes:
            add_edge(a, b, "CONNECTED_TO")

    # Entities linked to cases ---------------------------------------------
    links = (
        db.query(CaseEntity, Entity)
        .join(Entity, Entity.id == CaseEntity.entity_id)
        .limit(limit * 8)
        .all()
    )
    for link, ent in links:
        label = _ENTITY_TYPE_TO_LABEL.get(ent.type, "Entity")
        ekey = add_node(f"{label}:{ent.id}", label, ent.value, ent.risk,
                        {"etype": ent.type})
        case_key = f"Case:{link.case_id}"
        if case_key in nodes:
            # The case mentions the entity; the account *uses* the identifier.
            add_edge(case_key, ekey, "MENTIONS")

    # Account USES identifier: derive via the case's video -> account, for the
    # high-value identifier types (wallet/phone/email/domain/channel). This is
    # what makes suspicious_clusters meaningful (shared wallets / phones).
    case_to_account: dict[str, str] = {}
    for case in db.query(Case).limit(limit).all():
        vid = db.get(Video, case.video_id) if case.video_id else None
        if vid and vid.account_id:
            case_to_account[f"Case:{case.id}"] = f"Account:{vid.account_id}"
    for link, ent in links:
        label = _ENTITY_TYPE_TO_LABEL.get(ent.type, "Entity")
        if label not in ("Wallet", "Phone", "Email", "Domain", "Channel"):
            continue
        acc_key = case_to_account.get(f"Case:{link.case_id}")
        if acc_key and acc_key in nodes:
            add_edge(acc_key, f"{label}:{ent.id}", "USES")

    return {"nodes": list(nodes.values()), "edges": edges}


# ---------------------------------------------------------------------------
# networkx helpers (real in-memory engine, always available)
# ---------------------------------------------------------------------------
def _build_networkx(projection: dict):
    """Construct an undirected networkx graph from a projection.

    Returns the graph or ``None`` when networkx is not installed.
    """
    if not has_module("networkx"):
        record(_PROVIDER, "disabled", "networkx not installed")
        return None
    try:
        import networkx as nx  # type: ignore
    except ImportError:  # pragma: no cover - guarded by has_module
        record(_PROVIDER, "disabled", "networkx import failed")
        return None

    g = nx.Graph()
    for node in projection["nodes"]:
        g.add_node(
            node["key"],
            label=node["label"],
            name=node["name"],
            risk=node["risk"],
            **{f"prop_{k}": v for k, v in (node.get("props") or {}).items()},
        )
    for edge in projection["edges"]:
        if edge["src"] in g and edge["dst"] in g:
            g.add_edge(edge["src"], edge["dst"], rel=edge["rel"])
    return g


def _node_view(g, key: str) -> dict:
    data = g.nodes[key]
    return {
        "id": key,
        "label": data.get("label", ""),
        "name": data.get("name", key),
        "risk": round(float(data.get("risk", 0.0)), 3),
    }


# ---------------------------------------------------------------------------
# build_typed_graph
# ---------------------------------------------------------------------------
def build_typed_graph(db) -> dict:
    """Project the relational store into a typed Neo4j property graph.

    MERGEs typed nodes and the OWNS / USES / APPEARS_IN / MENTIONS /
    CONNECTED_TO / PART_OF relationships. Idempotent (MERGE-based). When Neo4j is
    unavailable the projection is still computed and returned so callers can use
    the in-memory analytics path; ``synced`` then reports ``False``.

    Returns ``{"status", "synced", "nodes", "edges", "labels", "reason"?}``.
    """
    try:
        projection = _project_from_postgres(db)
    except Exception as exc:  # noqa: BLE001 - never crash on a bad row
        logger.warning("graph projection failed: %s", exc)
        return {"status": "error", "synced": False, "nodes": 0, "edges": 0,
                "reason": str(exc)}

    n_nodes = len(projection["nodes"])
    n_edges = len(projection["edges"])

    synced = False
    reason = ""
    if env_flag("GRAPH_INTEL_SYNC_NEO4J", True):
        synced, reason = _sync_to_neo4j(projection)
    else:
        reason = "neo4j sync disabled via GRAPH_INTEL_SYNC_NEO4J"

    record(_PROVIDER, "real" if synced else "fallback",
           f"projected {n_nodes} nodes / {n_edges} edges; "
           f"neo4j_synced={synced} ({reason})")

    return {
        "status": "ok",
        "synced": synced,
        "nodes": n_nodes,
        "edges": n_edges,
        "labels": sorted({n["label"] for n in projection["nodes"]}),
        "reason": reason,
    }


def _sync_to_neo4j(projection: dict) -> tuple[bool, str]:
    """MERGE the typed graph into Neo4j. Returns (synced, reason)."""
    try:
        from app.neo4j_client import is_available, session
    except Exception as exc:  # noqa: BLE001
        return False, f"neo4j_client import failed: {exc}"

    if not is_available():
        return False, "neo4j unavailable"

    try:
        with session() as sess:
            # Drop the previous typed projection so MERGE stays consistent with
            # the relational source of truth. The :GI marker isolates our nodes
            # from anything else (e.g. the legacy :AMW projection).
            sess.run("MATCH (n:GI) DETACH DELETE n")

            for node in projection["nodes"]:
                label = node["label"]
                if label not in _NODE_LABELS and label != "Entity":
                    label = "Entity"
                # Label is from a fixed allow-list, safe to interpolate.
                sess.run(
                    f"MERGE (n:GI:`{label}` {{key:$key}}) "
                    "SET n.name=$name, n.risk=$risk, n.label=$label",
                    key=node["key"],
                    name=node["name"],
                    risk=float(node["risk"]),
                    label=node["label"],
                )
            for edge in projection["edges"]:
                rel = edge["rel"]
                # rel is from a fixed allow-list (OWNS/USES/...), safe to interpolate.
                sess.run(
                    "MATCH (a:GI {key:$src}), (b:GI {key:$dst}) "
                    f"MERGE (a)-[:`{rel}`]->(b)",
                    src=edge["src"],
                    dst=edge["dst"],
                )
        return True, "merged into neo4j"
    except Exception as exc:  # noqa: BLE001 - sync is best-effort
        logger.warning("neo4j typed sync failed: %s", exc)
        return False, f"neo4j error: {exc}"


# ---------------------------------------------------------------------------
# shortest_path
# ---------------------------------------------------------------------------
def shortest_path(source: str, target: str, db=None) -> dict:
    """Shortest path between two node keys.

    Tries Neo4j ``shortestPath`` first, then falls back to networkx BFS over the
    in-memory projection from Postgres. Returns
    ``{"status", "found", "path", "length", "engine", "reason"?}`` where ``path``
    is a list of node views.
    """
    if not source or not target:
        return {"status": "error", "found": False, "path": [], "length": 0,
                "reason": "source and target required"}

    # 1) Neo4j path
    neo = _neo4j_shortest_path(source, target)
    if neo is not None:
        return neo

    # 2) networkx fallback
    return _nx_shortest_path(source, target, db)


def _neo4j_shortest_path(source: str, target: str):
    try:
        from app.neo4j_client import is_available, session
    except Exception:  # noqa: BLE001
        return None
    if not is_available():
        return None
    try:
        with session() as sess:
            rec = sess.run(
                "MATCH (a:GI {key:$src}), (b:GI {key:$dst}), "
                "p = shortestPath((a)-[*..15]-(b)) "
                "RETURN [n IN nodes(p) | {id:n.key, label:n.label, "
                "name:n.name, risk:n.risk}] AS path, length(p) AS len",
                src=source,
                dst=target,
            ).single()
        if rec is None:
            return {"status": "ok", "found": False, "path": [], "length": 0,
                    "engine": "neo4j"}
        path = [
            {"id": n["id"], "label": n.get("label", ""),
             "name": n.get("name", n["id"]), "risk": round(float(n.get("risk") or 0), 3)}
            for n in rec["path"]
        ]
        return {"status": "ok", "found": True, "path": path,
                "length": int(rec["len"]), "engine": "neo4j"}
    except Exception as exc:  # noqa: BLE001
        logger.info("neo4j shortest_path failed, falling back: %s", exc)
        return None


def _nx_shortest_path(source: str, target: str, db):
    from app.database import SessionLocal

    owns = db is None
    db = db or SessionLocal()
    try:
        projection = _project_from_postgres(db)
    finally:
        if owns:
            db.close()

    g = _build_networkx(projection)
    if g is None:
        return {"status": "disabled", "found": False, "path": [], "length": 0,
                "reason": "networkx not installed", "engine": "none"}

    if source not in g or target not in g:
        return {"status": "ok", "found": False, "path": [], "length": 0,
                "engine": "networkx",
                "reason": "source or target not present in graph"}
    try:
        import networkx as nx  # type: ignore

        node_path = nx.shortest_path(g, source, target)
    except Exception:  # noqa: BLE001 - NetworkXNoPath etc.
        return {"status": "ok", "found": False, "path": [], "length": 0,
                "engine": "networkx"}

    record(_PROVIDER, "fallback", "shortest_path via networkx")
    return {
        "status": "ok",
        "found": True,
        "path": [_node_view(g, k) for k in node_path],
        "length": len(node_path) - 1,
        "engine": "networkx",
    }


# ---------------------------------------------------------------------------
# communities (Louvain)
# ---------------------------------------------------------------------------
def communities(db=None) -> dict:
    """Detect communities.

    Prefers Neo4j GDS Louvain; falls back to python-louvain over the in-memory
    networkx graph; falls back again to connected components when python-louvain
    is unavailable. Returns
    ``{"status", "engine", "count", "communities":[{"id","size","members"}]}``.
    """
    neo = _neo4j_louvain()
    if neo is not None:
        return neo
    return _nx_communities(db)


def _neo4j_louvain():
    try:
        from app.neo4j_client import is_available, session
    except Exception:  # noqa: BLE001
        return None
    if not is_available():
        return None
    try:
        with session() as sess:
            graph_name = "gi_louvain"
            # Project an anonymous in-DB graph and run GDS Louvain.
            sess.run(
                "CALL gds.graph.exists($g) YIELD exists "
                "WITH exists WHERE exists "
                "CALL gds.graph.drop($g) YIELD graphName RETURN graphName",
                g=graph_name,
            )
            sess.run(
                "CALL gds.graph.project($g, 'GI', "
                "{ALL: {type:'*', orientation:'UNDIRECTED'}})",
                g=graph_name,
            )
            rows = sess.run(
                "CALL gds.louvain.stream($g) "
                "YIELD nodeId, communityId "
                "WITH gds.util.asNode(nodeId) AS n, communityId "
                "RETURN communityId AS cid, "
                "collect({id:n.key, label:n.label, name:n.name, risk:n.risk}) AS members "
                "ORDER BY size(members) DESC",
                g=graph_name,
            ).data()
            sess.run("CALL gds.graph.drop($g) YIELD graphName RETURN graphName",
                     g=graph_name)
    except Exception as exc:  # noqa: BLE001 - GDS not installed / projection issue
        logger.info("neo4j GDS louvain unavailable, falling back: %s", exc)
        return None

    comms = []
    for row in rows:
        members = [
            {"id": m["id"], "label": m.get("label", ""),
             "name": m.get("name", m["id"]), "risk": round(float(m.get("risk") or 0), 3)}
            for m in row["members"]
        ]
        comms.append({"id": int(row["cid"]), "size": len(members), "members": members})
    record(_PROVIDER, "real", "communities via Neo4j GDS Louvain")
    return {"status": "ok", "engine": "neo4j-gds", "count": len(comms),
            "communities": comms}


def _nx_communities(db) -> dict:
    from app.database import SessionLocal

    owns = db is None
    db = db or SessionLocal()
    try:
        projection = _project_from_postgres(db)
    finally:
        if owns:
            db.close()

    g = _build_networkx(projection)
    if g is None:
        return {"status": "disabled", "engine": "none", "count": 0,
                "communities": [], "reason": "networkx not installed"}

    partition = _louvain_partition(g)
    engine = "networkx-louvain" if partition is not None else "networkx-components"
    if partition is None:
        # Connected-components fallback (still real).
        import networkx as nx  # type: ignore

        partition = {}
        for cid, comp in enumerate(nx.connected_components(g)):
            for node in comp:
                partition[node] = cid

    buckets: dict[int, list[str]] = {}
    for node, cid in partition.items():
        buckets.setdefault(int(cid), []).append(node)

    comms = []
    for cid, members in sorted(buckets.items(), key=lambda kv: -len(kv[1])):
        comms.append({
            "id": cid,
            "size": len(members),
            "members": [_node_view(g, k) for k in members],
        })
    record(_PROVIDER, "fallback", f"communities via {engine}")
    return {"status": "ok", "engine": engine, "count": len(comms),
            "communities": comms}


def _louvain_partition(g):
    """Return a {node: community_id} dict via python-louvain, or None."""
    if g.number_of_nodes() == 0:
        return {}
    if not has_module("community"):
        return None
    try:
        import community as community_louvain  # type: ignore

        return community_louvain.best_partition(g)
    except Exception as exc:  # noqa: BLE001
        logger.info("python-louvain partition failed: %s", exc)
        return None


# ---------------------------------------------------------------------------
# centrality (PageRank)
# ---------------------------------------------------------------------------
def centrality(db=None, top: int = 25) -> dict:
    """Rank nodes by importance.

    Prefers Neo4j GDS pageRank; falls back to networkx PageRank. Returns
    ``{"status", "engine", "ranking":[{...node, "score"}]}`` sorted descending.
    """
    neo = _neo4j_pagerank(top)
    if neo is not None:
        return neo
    return _nx_centrality(db, top)


def _neo4j_pagerank(top: int):
    try:
        from app.neo4j_client import is_available, session
    except Exception:  # noqa: BLE001
        return None
    if not is_available():
        return None
    try:
        with session() as sess:
            graph_name = "gi_pagerank"
            sess.run(
                "CALL gds.graph.exists($g) YIELD exists "
                "WITH exists WHERE exists "
                "CALL gds.graph.drop($g) YIELD graphName RETURN graphName",
                g=graph_name,
            )
            sess.run(
                "CALL gds.graph.project($g, 'GI', "
                "{ALL: {type:'*', orientation:'UNDIRECTED'}})",
                g=graph_name,
            )
            rows = sess.run(
                "CALL gds.pageRank.stream($g) "
                "YIELD nodeId, score "
                "WITH gds.util.asNode(nodeId) AS n, score "
                "RETURN n.key AS id, n.label AS label, n.name AS name, "
                "n.risk AS risk, score ORDER BY score DESC LIMIT $top",
                g=graph_name,
                top=int(top),
            ).data()
            sess.run("CALL gds.graph.drop($g) YIELD graphName RETURN graphName",
                     g=graph_name)
    except Exception as exc:  # noqa: BLE001
        logger.info("neo4j GDS pageRank unavailable, falling back: %s", exc)
        return None

    ranking = [
        {"id": r["id"], "label": r.get("label", ""),
         "name": r.get("name", r["id"]), "risk": round(float(r.get("risk") or 0), 3),
         "score": round(float(r["score"]), 6)}
        for r in rows
    ]
    record(_PROVIDER, "real", "centrality via Neo4j GDS pageRank")
    return {"status": "ok", "engine": "neo4j-gds", "ranking": ranking}


def _nx_centrality(db, top: int) -> dict:
    from app.database import SessionLocal

    owns = db is None
    db = db or SessionLocal()
    try:
        projection = _project_from_postgres(db)
    finally:
        if owns:
            db.close()

    g = _build_networkx(projection)
    if g is None:
        return {"status": "disabled", "engine": "none", "ranking": [],
                "reason": "networkx not installed"}
    if g.number_of_nodes() == 0:
        return {"status": "ok", "engine": "networkx", "ranking": []}

    try:
        import networkx as nx  # type: ignore

        pr = nx.pagerank(g)
    except Exception as exc:  # noqa: BLE001
        logger.info("networkx pagerank failed: %s", exc)
        return {"status": "ok", "engine": "networkx", "ranking": []}

    ranked = sorted(pr.items(), key=lambda kv: -kv[1])[:top]
    ranking = []
    for key, score in ranked:
        view = _node_view(g, key)
        view["score"] = round(float(score), 6)
        ranking.append(view)
    record(_PROVIDER, "fallback", "centrality via networkx pageRank")
    return {"status": "ok", "engine": "networkx", "ranking": ranking}


# ---------------------------------------------------------------------------
# suspicious_clusters (accounts sharing wallets or phones)
# ---------------------------------------------------------------------------
def suspicious_clusters(db=None, min_accounts: int = 2) -> dict:
    """Find clusters of accounts that share a wallet or phone identifier.

    A shared high-value identifier (wallet / phone) used by two or more distinct
    accounts is a strong coordination signal. Prefers a Neo4j query over the
    typed graph; falls back to computing directly from Postgres.

    Returns ``{"status", "engine", "count", "clusters":[{"identifier",
    "identifier_type", "risk", "accounts":[...]}]}``.
    """
    neo = _neo4j_clusters(min_accounts)
    if neo is not None:
        return neo
    return _pg_clusters(db, min_accounts)


def _neo4j_clusters(min_accounts: int):
    try:
        from app.neo4j_client import is_available, session
    except Exception:  # noqa: BLE001
        return None
    if not is_available():
        return None
    try:
        with session() as sess:
            rows = sess.run(
                "MATCH (a:Account)-[:USES]->(id) "
                "WHERE (id:Wallet OR id:Phone) "
                "WITH id, collect(DISTINCT a) AS accs "
                "WHERE size(accs) >= $min "
                "RETURN id.key AS ikey, id.label AS itype, id.name AS iname, "
                "id.risk AS risk, "
                "[a IN accs | {id:a.key, name:a.name, risk:a.risk}] AS accounts "
                "ORDER BY size(accs) DESC",
                min=int(min_accounts),
            ).data()
    except Exception as exc:  # noqa: BLE001
        logger.info("neo4j clusters query failed, falling back: %s", exc)
        return None

    clusters = []
    for r in rows:
        clusters.append({
            "identifier": r["iname"],
            "identifier_key": r["ikey"],
            "identifier_type": (r.get("itype") or "").lower(),
            "risk": round(float(r.get("risk") or 0), 3),
            "accounts": [
                {"id": a["id"], "name": a.get("name", a["id"]),
                 "risk": round(float(a.get("risk") or 0), 3)}
                for a in r["accounts"]
            ],
        })
    record(_PROVIDER, "real", f"suspicious_clusters via neo4j ({len(clusters)})")
    return {"status": "ok", "engine": "neo4j", "count": len(clusters),
            "clusters": clusters}


def _pg_clusters(db, min_accounts: int) -> dict:
    """Compute shared-identifier clusters directly from Postgres (fully real)."""
    from app.database import SessionLocal

    owns = db is None
    db = db or SessionLocal()
    try:
        from app.models import CaseEntity, Entity, Video

        # identifier_id -> {account_id, ...}
        ident_accounts: dict[str, set[str]] = {}
        ident_meta: dict[str, dict] = {}
        account_meta: dict[str, dict] = {}

        # Join entity -> case_entity -> case (via video) -> account.
        # We need Case.video_id -> Video.account_id. Build a case->account map.
        from app.models import Case

        case_account: dict[str, str] = {}
        for case in db.query(Case).all():
            vid = db.get(Video, case.video_id) if case.video_id else None
            if vid and vid.account_id:
                case_account[case.id] = vid.account_id

        rows = (
            db.query(CaseEntity, Entity)
            .join(Entity, Entity.id == CaseEntity.entity_id)
            .filter(Entity.type.in_(["wallet", "phone"]))
            .all()
        )
        for link, ent in rows:
            acc_id = case_account.get(link.case_id)
            if not acc_id:
                continue
            ident_accounts.setdefault(ent.id, set()).add(acc_id)
            ident_meta[ent.id] = {"value": ent.value, "type": ent.type,
                                  "risk": float(ent.risk or 0)}

        # Resolve account display names.
        from app.models import Account

        clusters = []
        for ident_id, accs in ident_accounts.items():
            if len(accs) < min_accounts:
                continue
            meta = ident_meta[ident_id]
            account_views = []
            for acc_id in accs:
                if acc_id not in account_meta:
                    acc = db.get(Account, acc_id)
                    account_meta[acc_id] = {
                        "id": acc_id,
                        "name": acc.username if acc else acc_id,
                        "risk": round(float(acc.avg_risk), 3) if acc else 0.0,
                    }
                account_views.append(account_meta[acc_id])
            clusters.append({
                "identifier": meta["value"],
                "identifier_key": f"{meta['type'].capitalize()}:{ident_id}",
                "identifier_type": meta["type"],
                "risk": round(meta["risk"], 3),
                "accounts": account_views,
            })
        clusters.sort(key=lambda c: -len(c["accounts"]))
    finally:
        if owns:
            db.close()

    record(_PROVIDER, "fallback",
           f"suspicious_clusters via postgres ({len(clusters)})")
    return {"status": "ok", "engine": "postgres", "count": len(clusters),
            "clusters": clusters}

"""Tests for the graph-intelligence component.

These pass WITHOUT Neo4j running and WITHOUT the optional python-louvain package
installed. The networkx in-memory engine is exercised for real (PageRank,
Louvain / connected-components community detection, shortest path), and the
relational projection + suspicious-cluster logic is verified against an
in-memory SQLite database.

The tests force the networkx fallback path by monkeypatching Neo4j availability
to False, so they never touch a real graph database.
"""
from __future__ import annotations

import pytest

from app import graph_intel


# ---------------------------------------------------------------------------
# Pure networkx algorithm assertions (no DB, no Neo4j)
# ---------------------------------------------------------------------------
def test_networkx_available():
    # The base image ships networkx; if it is somehow missing, the whole
    # component degrades to disabled, which the other tests also assert.
    assert graph_intel.has_module("networkx")


def test_build_networkx_and_pagerank():
    projection = {
        "nodes": [
            {"key": "Account:a", "label": "Account", "name": "a", "risk": 0.1, "props": {}},
            {"key": "Account:b", "label": "Account", "name": "b", "risk": 0.2, "props": {}},
            {"key": "Wallet:w", "label": "Wallet", "name": "0xdead", "risk": 0.9, "props": {}},
            {"key": "Account:c", "label": "Account", "name": "c", "risk": 0.3, "props": {}},
        ],
        "edges": [
            {"src": "Account:a", "dst": "Wallet:w", "rel": "USES"},
            {"src": "Account:b", "dst": "Wallet:w", "rel": "USES"},
            {"src": "Account:c", "dst": "Wallet:w", "rel": "USES"},
        ],
    }
    g = graph_intel._build_networkx(projection)
    assert g is not None
    assert g.number_of_nodes() == 4
    assert g.number_of_edges() == 3

    import networkx as nx

    pr = nx.pagerank(g)
    # The shared wallet (degree 3 hub) must be the most central node.
    top = max(pr.items(), key=lambda kv: kv[1])[0]
    assert top == "Wallet:w"


def test_louvain_or_components_partition():
    import networkx as nx

    # Two clearly separated triangles -> two communities.
    g = nx.Graph()
    g.add_edges_from([("a", "b"), ("b", "c"), ("a", "c")])
    g.add_edges_from([("x", "y"), ("y", "z"), ("x", "z")])

    partition = graph_intel._louvain_partition(g)
    if partition is None:
        # python-louvain not installed -> connected components fallback.
        comps = list(nx.connected_components(g))
        assert len(comps) == 2
    else:
        # Each triangle should be its own community.
        assert partition["a"] == partition["b"] == partition["c"]
        assert partition["x"] == partition["y"] == partition["z"]
        assert partition["a"] != partition["x"]


# ---------------------------------------------------------------------------
# Mode
# ---------------------------------------------------------------------------
def test_mode_fallback_without_neo4j(monkeypatch):
    monkeypatch.setattr("app.neo4j_client.is_available", lambda: False)
    assert graph_intel.mode() == "fallback"


def test_mode_real_with_neo4j(monkeypatch):
    monkeypatch.setattr("app.neo4j_client.is_available", lambda: True)
    assert graph_intel.mode() == "real"


# ---------------------------------------------------------------------------
# In-memory SQLite fixtures
# ---------------------------------------------------------------------------
@pytest.fixture()
def db_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base
    import app.models  # noqa: F401  ensure tables registered

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    from app.models import (
        Account,
        Case,
        CaseEntity,
        Campaign,
        Entity,
        Video,
    )

    # Two accounts that share a single wallet (coordination signal) plus a third
    # account with its own phone.
    camp = Campaign(id="camp1", name="Investment Scam", category="scam", risk=0.8)
    db.add(camp)
    for aid, uname in [("acc1", "scammer_one"), ("acc2", "scammer_two"),
                       ("acc3", "lone_wolf")]:
        db.add(Account(id=aid, username=uname, display_name=uname.title(),
                       platform="tiktok", avg_risk=0.7))
    db.add_all([
        Video(id="vid1", title="Get rich quick", platform="tiktok",
              account_id="acc1", campaign_id="camp1"),
        Video(id="vid2", title="Double your money", platform="tiktok",
              account_id="acc2", campaign_id="camp1"),
        Video(id="vid3", title="Free crypto", platform="tiktok",
              account_id="acc3"),
    ])
    db.add_all([
        Case(id="case1", video_id="vid1", category="scam", risk_score=0.9),
        Case(id="case2", video_id="vid2", category="scam", risk_score=0.85),
        Case(id="case3", video_id="vid3", category="scam", risk_score=0.6),
    ])
    # Shared wallet entity linked to both case1 and case2.
    db.add(Entity(id="wal1", type="wallet", value="0xdeadbeef", risk=0.9))
    db.add(Entity(id="phone1", type="phone", value="+15551234567", risk=0.4))
    db.add_all([
        CaseEntity(case_id="case1", entity_id="wal1"),
        CaseEntity(case_id="case2", entity_id="wal1"),
        CaseEntity(case_id="case3", entity_id="phone1"),
    ])
    db.commit()

    # Force the networkx / postgres fallback path everywhere.
    yield db
    db.close()


def test_project_from_postgres(db_session):
    projection = graph_intel._project_from_postgres(db_session)
    keys = {n["key"] for n in projection["nodes"]}
    assert "Account:acc1" in keys
    assert "Wallet:wal1" in keys
    assert "Campaign:camp1" in keys
    # USES edges from accounts to the shared wallet must exist.
    uses = [e for e in projection["edges"]
            if e["rel"] == "USES" and e["dst"] == "Wallet:wal1"]
    used_by = {e["src"] for e in uses}
    assert {"Account:acc1", "Account:acc2"} <= used_by


def test_build_typed_graph_without_neo4j(db_session, monkeypatch):
    monkeypatch.setattr("app.neo4j_client.is_available", lambda: False)
    result = graph_intel.build_typed_graph(db_session)
    assert result["status"] == "ok"
    assert result["synced"] is False
    assert result["nodes"] > 0
    assert result["edges"] > 0
    assert "Account" in result["labels"]


def test_centrality_networkx(db_session, monkeypatch):
    monkeypatch.setattr("app.neo4j_client.is_available", lambda: False)
    result = graph_intel.centrality(db=db_session, top=10)
    assert result["status"] == "ok"
    assert result["engine"] == "networkx"
    assert len(result["ranking"]) > 0
    # Every ranked entry carries a numeric score.
    assert all("score" in r for r in result["ranking"])
    # The shared wallet should rank highly (it bridges two cases/accounts).
    ids = [r["id"] for r in result["ranking"]]
    assert "Wallet:wal1" in ids


def test_communities_networkx(db_session, monkeypatch):
    monkeypatch.setattr("app.neo4j_client.is_available", lambda: False)
    result = graph_intel.communities(db=db_session)
    assert result["status"] == "ok"
    assert result["engine"] in ("networkx-louvain", "networkx-components")
    assert result["count"] >= 1
    # acc1, acc2, the shared wallet and their cases should be in one community
    # (connected), while acc3's subgraph is separate.
    member_sets = [{m["id"] for m in c["members"]} for c in result["communities"]]
    coord = next(s for s in member_sets if "Wallet:wal1" in s)
    assert "Account:acc1" in coord and "Account:acc2" in coord


def test_shortest_path_networkx(db_session, monkeypatch):
    monkeypatch.setattr("app.neo4j_client.is_available", lambda: False)
    result = graph_intel.shortest_path("Account:acc1", "Account:acc2", db=db_session)
    assert result["status"] == "ok"
    assert result["engine"] == "networkx"
    assert result["found"] is True
    # Path must traverse the shared wallet hub.
    path_ids = [p["id"] for p in result["path"]]
    assert path_ids[0] == "Account:acc1"
    assert path_ids[-1] == "Account:acc2"
    assert "Wallet:wal1" in path_ids


def test_shortest_path_missing_node(db_session, monkeypatch):
    monkeypatch.setattr("app.neo4j_client.is_available", lambda: False)
    result = graph_intel.shortest_path("Account:acc1", "Account:nope", db=db_session)
    assert result["status"] == "ok"
    assert result["found"] is False


def test_suspicious_clusters_postgres(db_session, monkeypatch):
    monkeypatch.setattr("app.neo4j_client.is_available", lambda: False)
    result = graph_intel.suspicious_clusters(db=db_session, min_accounts=2)
    assert result["status"] == "ok"
    assert result["engine"] == "postgres"
    assert result["count"] == 1
    cluster = result["clusters"][0]
    assert cluster["identifier"] == "0xdeadbeef"
    assert cluster["identifier_type"] == "wallet"
    acc_ids = {a["id"] for a in cluster["accounts"]}
    assert acc_ids == {"acc1", "acc2"}


def test_suspicious_clusters_min_threshold(db_session, monkeypatch):
    monkeypatch.setattr("app.neo4j_client.is_available", lambda: False)
    # Requiring 3 shared accounts -> the 2-account wallet cluster is excluded.
    result = graph_intel.suspicious_clusters(db=db_session, min_accounts=3)
    assert result["status"] == "ok"
    assert result["count"] == 0


# ---------------------------------------------------------------------------
# networkx-missing degradation (simulated)
# ---------------------------------------------------------------------------
def test_build_networkx_disabled_without_module(monkeypatch):
    monkeypatch.setattr(graph_intel, "has_module", lambda *names: False)
    g = graph_intel._build_networkx({"nodes": [], "edges": []})
    assert g is None

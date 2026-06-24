"""Neo4j driver wrapper.

Neo4j is treated as an *optional* enrichment store: the relational database is
the source of truth for the investigation graph, and the API can always rebuild
the graph from Postgres.  Every Neo4j call is therefore best-effort and degrades
gracefully when the database is unavailable (e.g. still starting up).
"""
from __future__ import annotations

import logging
from contextlib import contextmanager

from neo4j import GraphDatabase
from neo4j.exceptions import Neo4jError, ServiceUnavailable

from app.config import settings

logger = logging.getLogger("amw.neo4j")
import time

_driver = None
_probe: dict = {"ts": 0.0, "ok": False}
_PROBE_TTL = 30.0


def get_driver():
    global _driver
    if _driver is None:
        _driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
            connection_timeout=5,
        )
    return _driver


@contextmanager
def session():
    drv = get_driver()
    sess = drv.session()
    try:
        yield sess
    finally:
        sess.close()


def is_available() -> bool:
    if not settings.neo4j_uri:
        return False
    now = time.time()
    if (now - _probe["ts"]) > _PROBE_TTL:
        try:
            drv = get_driver()
            drv.verify_connectivity()
            _probe.update(ts=now, ok=True)
        except (ServiceUnavailable, Neo4jError, OSError, Exception) as exc:  # noqa: BLE001
            logger.warning("Neo4j unavailable: %s", exc)
            _probe.update(ts=now, ok=False)
    return _probe["ok"]


def sync_graph(nodes: list[dict], edges: list[dict]) -> bool:
    """Push the full investigation graph into Neo4j (best effort)."""
    if not is_available():
        return False
    try:
        with session() as sess:
            sess.run("MATCH (n:AMW) DETACH DELETE n")
            for node in nodes:
                sess.run(
                    "CREATE (n:AMW {id:$id, type:$type, label:$label, risk:$risk})",
                    id=node["id"],
                    type=node["type"],
                    label=node["label"],
                    risk=float(node.get("risk", 0) or 0),
                )
            for edge in edges:
                sess.run(
                    """
                    MATCH (a:AMW {id:$src}), (b:AMW {id:$dst})
                    CREATE (a)-[:REL {label:$label}]->(b)
                    """,
                    src=edge["source"],
                    dst=edge["target"],
                    label=edge.get("label", "linked"),
                )
        logger.info("Synced %d nodes / %d edges to Neo4j", len(nodes), len(edges))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Neo4j sync failed: %s", exc)
        return False

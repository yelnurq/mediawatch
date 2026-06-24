"""FastAPI application entrypoint."""
from __future__ import annotations

import importlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import Base, engine

# MVP routers (always present).
from app.routers import (
    accounts,
    admin,
    analytics,
    campaigns,
    cases,
    comments,
    copilot,
    dashboard,
    entities,
    geo,
    graph,
    ingest,
    patterns,
    reports,
    review,
    stream,
    system,
    threats,
    videos,
    watchlists,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("amw")

# Production model modules — imported so their tables register on Base.metadata
# before create_all / migrations. Missing modules are tolerated.
_MODEL_MODULES = [
    "app.models",
    "app.models_collect",
    "app.models_perception",
    "app.models_ocr",
    "app.models_detection",
    "app.models_ml",
    "app.models_enrich",
    "app.models_intel",
    "app.models_ops",
    "app.models_digest",
    "app.models_rules",
    "app.models_media",
    "app.security.models",
]

# Production routers added by the capability-gated provider layer. Each is
# included defensively so an optional module never blocks application boot.
_PRODUCTION_ROUTERS = [
    "app.routers.collectors",
    "app.routers.asr",
    "app.routers.faces",
    "app.routers.ner",
    "app.routers.risk",
    "app.routers.graph_intel",
    "app.routers.copilot_v2",
    "app.routers.enrichment",
    "app.routers.geo_intel",
    "app.routers.auth",
    "app.routers.gdpr",
    # Palantir-upgrade: OpenAI intelligence + scheme analytics (RU)
    "app.routers.ai",
    "app.routers.case_intel",
    "app.routers.similar",
    # intel_ops must precede networks so its static /networks/auto route wins
    # over networks' /networks/{id}.
    "app.routers.intel_ops",
    "app.routers.networks",
    "app.routers.manual",
    # Advanced: media+vision, platform AI analyst
    "app.routers.media",
    "app.routers.analyst",
    # Round 4: LLM classify/translate, digests+notify, batch+zip, rules+weights+audit
    "app.routers.classify",
    "app.routers.digests",
    "app.routers.batch",
    "app.routers.export_bundle",
    "app.routers.rules",
    # Round 5: domain features — duplicates/operators, compliance, active-learning
    "app.routers.duplicates",
    "app.routers.compliance",
    "app.routers.learning",
    # Investigation workflow (guided end-to-end analyst flow)
    "app.routers.workflow",
]


def _import_models() -> None:
    for mod in _MODEL_MODULES:
        try:
            importlib.import_module(mod)
        except Exception as exc:  # noqa: BLE001
            logger.warning("model module %s not loaded: %s", mod, exc)


def _ensure_schema_extras() -> None:
    """Idempotently add additive columns that post-date the baseline schema, so
    existing databases gain them without a migration (migrations are off by
    default; create_all only creates missing tables, never new columns)."""
    from sqlalchemy import text

    stmts = [
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS media_count INTEGER DEFAULT 0",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS external_links JSON DEFAULT '[]'::json",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS contacts JSON DEFAULT '[]'::json",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS last_analyzed_at TIMESTAMP",
        "ALTER TABLE cases ADD COLUMN IF NOT EXISTS content_risk DOUBLE PRECISION",
        "ALTER TABLE cases ADD COLUMN IF NOT EXISTS risk_audio DOUBLE PRECISION DEFAULT 0",
    ]
    try:
        with engine.begin() as conn:
            for s in stmts:
                conn.execute(text(s))
        logger.info("schema extras ensured (accounts profile columns)")
    except Exception as exc:  # noqa: BLE001
        logger.warning("ensure schema extras skipped: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    _import_models()

    if settings.reset_db_on_startup:
        logger.warning("DEV reset: dropping all tables (reset_db_on_startup=true)")
        Base.metadata.drop_all(bind=engine)

    if settings.run_migrations_on_startup:
        try:
            from alembic import command
            from alembic.config import Config

            cfg = Config("alembic.ini")
            command.upgrade(cfg, "head")
            logger.info("Alembic migrations applied (head)")
        except Exception as exc:  # noqa: BLE001
            logger.exception("Alembic upgrade failed, falling back to create_all: %s", exc)
            Base.metadata.create_all(bind=engine)
    else:
        # Additive, non-destructive: creates any missing tables only.
        Base.metadata.create_all(bind=engine)

    _ensure_schema_extras()

    if settings.seed_on_startup:
        try:
            from app.seed import seed

            logger.info("Startup seed: %s", seed())
        except Exception as exc:  # noqa: BLE001
            logger.exception("Seeding failed: %s", exc)

        try:
            from app.graph_builder import build_graph
            from app.neo4j_client import sync_graph

            nodes, edges = build_graph(limit=400)
            synced = sync_graph(
                [n.model_dump() for n in nodes], [e.model_dump() for e in edges]
            )
            logger.info("Neo4j graph sync: %s", synced)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Neo4j sync skipped: %s", exc)

    # Apply analyst-tuned risk weights persisted in AppSetting (if any).
    try:
        import json as _json

        from app.database import SessionLocal
        from app.risk_engine import set_runtime_weights
        from app.settings_store import get_setting

        _db = SessionLocal()
        try:
            raw = get_setting(_db, "risk_weights", "")
            if raw:
                set_runtime_weights(_json.loads(raw))
                logger.info("Applied persisted risk weights")
        finally:
            _db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("risk weights load skipped: %s", exc)

    logger.info("Capabilities: %s", _safe_capabilities())

    # WS-D — citizen Telegram bot (receiving). Single getUpdates consumer, started ONLY here
    # in the backend (never the worker) to avoid a 409 conflict. Gated on CITIZEN_BOT_ENABLED;
    # a no-op when off. Operator outbound alerts (notify.send_telegram) are unaffected.
    _bot_handle = None
    try:
        from app.telegram_bot import start_citizen_bot

        _bot_handle = start_citizen_bot()
    except Exception as exc:  # noqa: BLE001
        logger.warning("citizen bot not started: %s", exc)

    try:
        yield
    finally:
        if _bot_handle is not None:
            try:
                from app.telegram_bot import stop_citizen_bot

                stop_citizen_bot(_bot_handle)
            except Exception:  # noqa: BLE001
                pass


def _safe_capabilities() -> dict:
    try:
        from app.capabilities import report

        return report().get("summary", {})
    except Exception:  # noqa: BLE001
        return {}


app = FastAPI(
    title=settings.app_name,
    version=settings.api_version,
    description="AI-powered Fraud, Gambling & Scam Investigation Platform",
    lifespan=lifespan,
)

import time
from fastapi import Request

@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start_time = time.perf_counter()
    response = await call_next(request)
    process_time = time.perf_counter() - start_time
    logger.info("ASGI Request to %s took %.6f seconds", request.url.path, process_time)
    return response

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---- Security middleware + rate limiting (opt-in via AUTH_ENABLED) ----
try:
    from app.security.ratelimit import register_rate_limiting

    register_rate_limiting(app)
except Exception as exc:  # noqa: BLE001
    logger.warning("rate limiting not enabled: %s", exc)

try:
    from app.security.audit import AuditMiddleware

    app.add_middleware(AuditMiddleware)
except Exception as exc:  # noqa: BLE001
    logger.warning("audit middleware not enabled: %s", exc)

# ---- Observability (Prometheus /metrics, OTel, Sentry) ----
try:
    from app.observability import instrument

    instrument(app)
except Exception as exc:  # noqa: BLE001
    logger.warning("observability not enabled: %s", exc)

# ---- MVP routers ----
for router in (
    dashboard.router,
    cases.router,
    threats.router,
    campaigns.router,
    entities.router,
    accounts.router,
    graph.router,
    geo.router,
    copilot.router,
    reports.router,
    videos.router,
    admin.router,
    ingest.router,
    review.router,
    patterns.router,
    analytics.router,
    watchlists.router,
    comments.router,
    system.router,
    stream.router,
):
    app.include_router(router, prefix="/api")

# ---- Production provider routers (defensive) ----
for dotted in _PRODUCTION_ROUTERS:
    try:
        mod = importlib.import_module(dotted)
        app.include_router(mod.router, prefix="/api")
        logger.info("router mounted: %s", dotted)
    except Exception as exc:  # noqa: BLE001
        logger.warning("router %s not mounted: %s", dotted, exc)


@app.get("/health")
def health():
    return {"status": "ok", "service": settings.app_name, "version": settings.api_version}


@app.get("/")
def root():
    return {"service": settings.app_name, "docs": "/docs", "health": "/health"}

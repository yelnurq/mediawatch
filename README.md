# 🛡️ AI Media Watch

**An AI-powered Fraud, Gambling & Scam Investigation Platform.**

AI Media Watch ingests social-media videos, runs them through a multi-stage AI
analysis pipeline (speech → ASR → OCR → visual detection → entity extraction →
risk scoring), and **automatically generates investigation cases** — complete
with explainable risk scores, extracted intelligence, campaign attribution, and
an investigation graph.

This is **not** a video analyzer. It is a **Financial Crime Intelligence
Platform** in the spirit of Palantir Gotham, Chainalysis, IBM i2 and
CrowdStrike Falcon — built with a dark, enterprise security-operations design.

---

## 🚀 Quick start

```bash
docker compose up --build
```

That single command builds and launches the entire stack and seeds a realistic
dataset on first boot.

| Service   | URL                              | Notes                                  |
| --------- | -------------------------------- | -------------------------------------- |
| Frontend  | http://localhost:8080            | Next.js dashboard (host port `8080`)   |
| Backend   | http://localhost:8001            | FastAPI — Swagger at `/docs`           |
| Backend   | http://localhost:8001/health     | Health check                           |

> **Port mapping.** The provided `docker-compose.yml` publishes the frontend on
> `10.0.1.34:8080` and the backend on `10.0.1.34:8001` (the host port `8000`
> was already taken). If you are running on a different machine, change the
> `ports:` host bindings — e.g. `"8080:3000"` and `"8001:8000"` — to publish on
> all interfaces, then open http://localhost:8080.

Postgres, Redis and Neo4j run **internally only** (no published host ports), as
defined in the compose file.

---

## 🧩 Architecture

```
                       ┌─────────────────────────────┐
                       │   Next.js 15 Frontend (3000) │
                       │  Tailwind · shadcn-style UI  │
                       │  Recharts · React Flow · FM  │
                       └──────────────┬──────────────┘
                                      │  /backend/* rewrite
                                      ▼
                       ┌─────────────────────────────┐
                       │   FastAPI Backend (8000)     │
                       │  REST API · Risk Engine      │
                       │  AI Pipeline · PDF Reports   │
                       └───┬─────────┬─────────┬──────┘
                           │         │         │
                  ┌────────▼──┐ ┌────▼────┐ ┌──▼─────────┐
                  │ Postgres  │ │  Redis  │ │   Neo4j    │
                  │ (source   │ │ (broker │ │  (graph    │
                  │  of truth)│ │  +cache)│ │  mirror)   │
                  └───────────┘ └────┬────┘ └────────────┘
                                     │
                            ┌────────▼────────┐
                            │ Celery Worker    │
                            │ (analysis jobs)  │
                            └──────────────────┘
```

### AI analysis pipeline

```
Video → Speech Extraction → Whisper (ASR) → OCR → Visual Detection
      → Entity Extraction → Risk Engine → Case Generation
```

Each stage lives in [`backend/app/pipeline.py`](backend/app/pipeline.py) as a
discrete, typed function. The default implementations are **deterministic
heuristic mocks**, but the orchestration is designed so a real model (Whisper,
a YOLO-style detector, an NER model, an LLM) can be dropped in behind the same
interface without changing the rest of the system.

### Risk engine

[`backend/app/risk_engine.py`](backend/app/risk_engine.py) combines five
weighted signal channels — **speech, OCR, visual, metadata, network** — into a
single explainable `0–100` risk score with a confidence and human-readable
contributing factors. Categories:

- Investment Fraud
- Pyramid Scheme
- Illegal Gambling
- Crypto Scam
- Giveaway Scam

---

## 🖥️ Modules

| # | Module | Route |
|---|--------|-------|
| 1 | Executive Dashboard (KPIs, charts, widgets) | `/` |
| 2 | Investigation Feed (filter / search / sort) | `/investigations` |
| 3 | Case Detail (verdict, evidence, entities, graph, report) | `/cases/{id}` |
| 4 | Threat Intelligence Center | `/threats` |
| 5 | Fraud Campaign Detection | `/campaigns` |
| 6 | Entity Intelligence | `/entities` |
| 7 | Account Intelligence | `/accounts` |
| 8 | Investigation Graph (React Flow) | `/graph` |
| 9 | Geographic Intelligence (heatmap) | `/geo` |
| 10 | AI Copilot (grounded chat) | `/copilot` |
| 11 | Report Generator (PDF export) | per-case button |
| 12 | **Continuous Collection** — always-on crawlers + live ingestion | `/collection` |
| 13 | **Review Queue** — risk-prioritized triage with analyst verdicts | `/queue` |
| 14 | **Detection Patterns** — indicator catalog with live coverage | `/patterns` |
| 15 | **Detection Analytics** — channel contribution, triage funnel | `/analytics` |
| 16 | **Watchlists & Alerts** — analyst terms + live notification centre | `/watchlists` |
| 17 | **System & Settings** — service health + runtime config | `/settings` |

### Operations & collaboration layer

- **Watchlists & alerting** — analyst-defined terms (keyword / wallet / telegram /
  domain / category) raise **alerts** automatically as videos are collected; the
  topbar **notification bell** lights up live (polls every 12s).
- **Command palette** — press **⌘K / Ctrl-K** anywhere to jump to any module or
  search investigations.
- **Case collaboration** — per-case **comment thread** and full **activity log**.
- **Bulk triage** — multi-select cases in the feed and confirm/escalate/dismiss
  in one action.
- **Entity enrichment** — wallets show simulated **on-chain analytics**, Telegram
  channels show **channel intelligence**, domains/phones/emails show OSINT-style
  enrichment.
- **System status** — `/settings` shows live health of Postgres / Redis / Neo4j /
  Celery, the risk-engine weights, and a toggle for autonomous collection.
- **Real-time SSE** — `GET /api/stream` emits a live Server-Sent-Events feed of
  ingestion / review / alert events.

Additional endpoints: `/api/watchlists`, `/api/alerts`, `/api/cases/{id}/comments`,
`/api/cases/bulk-review`, `/api/system/health`, `/api/system/config`, `/api/stream`,
`/api/entities/{id}` (now includes `enrichment`).

### Continuous collection & triage

The worker runs an embedded **Celery beat** scheduler that autonomously
"discovers" new videos every `AUTOCOLLECT_INTERVAL_SECONDS` (default 120s), runs
them through the pipeline and spins up fresh cases that wire into the existing
fraud networks — so the dataset and graph keep growing live. Analysts triage via
the **Review Queue** (confirm / escalate / dismiss), every action is written to a
per-case **activity log**, and cases carry an `analyst_verdict`.

Each case now also surfaces **audio markers** (tone / SFX / synthetic-voice
detection), a **subtitle/caption track**, and the exact **detection patterns**
that fired (with matched phrases) — covering video, audio, text, subtitle and
visual-marker analysis end to end.

Extra endpoints: `GET /api/sources`, `POST /api/ingest/run`, `GET /api/queue`,
`POST /api/cases/{id}/review`, `GET /api/cases/{id}/activity`, `GET /api/patterns`,
`GET /api/analytics`, `GET /api/activity`, `GET /api/cases/export.csv`.

---

## 📦 Tech stack

**Frontend:** Next.js 15 · TypeScript · TailwindCSS · shadcn-style components ·
Recharts · React Flow · Framer Motion
**Backend:** FastAPI · Python 3.12 · SQLAlchemy 2 · Celery · ReportLab
**Data:** PostgreSQL · Neo4j · Redis

---

## 🌱 Seed data

On first startup (`SEED_ON_STARTUP=true`) the backend deterministically
generates a believable dataset
([`backend/app/seed.py`](backend/app/seed.py)):

- **100** videos (≈60 fraudulent → cases, ≈40 benign)
- **60** investigation cases
- **25** accounts · **5** campaigns
- pooled entities: **20** Telegram · **10** websites · **5** wallets ·
  **5** phones · **5** emails
- case ↔ entity links, case-similarity relations, and geo coordinates

The dataset is identical across rebuilds (fixed random seed), and the graph is
mirrored into Neo4j on a best-effort basis.

---

## 🔌 Key API endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/dashboard` | KPIs, charts & widgets |
| GET | `/api/cases` | Investigation feed (filters, search, paging) |
| GET | `/api/cases/{id}` | Full case detail |
| GET | `/api/threats` | Emerging scams, campaigns, trending keywords |
| GET | `/api/campaigns` · `/api/campaigns/{id}` | Campaign detection |
| GET | `/api/entities` · `/api/entities/{id}` | Entity intelligence |
| GET | `/api/accounts` · `/api/accounts/{id}` | Account intelligence |
| GET | `/api/graph` | Investigation graph (Postgres-derived, Neo4j-synced) |
| GET | `/api/geo` | Geographic distribution & heatmap |
| POST | `/api/copilot` | Grounded AI copilot chat |
| GET | `/api/reports/{id}.pdf` | Generated PDF report |
| POST | `/api/videos/{id}/reanalyze` | Enqueue a Celery re-analysis job |

Interactive docs: **http://localhost:8001/docs**

---

## 🛠️ Local development (without Docker)

**Backend**

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# point DATABASE_URL / REDIS_URL / NEO4J_URI at local services
uvicorn app.main:app --reload --port 8000
```

**Frontend**

```bash
cd frontend
npm install
BACKEND_INTERNAL_URL=http://localhost:8000 npm run dev
# open http://localhost:3000
```

---

## 📁 Project layout

```
ai-media-watch/
├── docker-compose.yml
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── app/
│       ├── main.py            # FastAPI app + startup seed + Neo4j sync
│       ├── config.py          # env settings
│       ├── database.py        # SQLAlchemy engine/session
│       ├── models.py          # ORM models
│       ├── schemas.py         # Pydantic schemas
│       ├── risk_engine.py     # explainable risk scoring
│       ├── pipeline.py        # AI analysis pipeline (pluggable)
│       ├── tasks.py           # Celery tasks
│       ├── celery_app.py      # Celery instance
│       ├── neo4j_client.py    # best-effort Neo4j sync
│       ├── graph_builder.py   # graph from relational data
│       ├── seed.py            # deterministic seed data
│       └── routers/           # dashboard, cases, threats, campaigns,
│                              # entities, accounts, graph, geo, copilot,
│                              # reports, videos
└── frontend/
    ├── Dockerfile
    ├── next.config.js         # /backend/* → BACKEND_INTERNAL_URL rewrite
    ├── app/                   # App Router pages
    ├── components/            # UI primitives, charts, widgets, layout
    └── lib/                   # api client, types, formatting
```

---

## ⚠️ Notes

- All AI outputs are **mocked but realistic** and deterministic. The design
  cleanly separates orchestration from model inference so real models can be
  plugged in later.
- This platform produces machine-generated intelligence for analyst triage and
  is not a substitute for human review before enforcement action.

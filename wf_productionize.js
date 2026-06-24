export const meta = {
  name: 'amw-productionize',
  description: 'Replace every simulated module of AI Media Watch with real capability-gated production implementations',
  phases: [
    { title: 'Collectors' },
    { title: 'Perception' },
    { title: 'Reasoning' },
    { title: 'Platform' },
  ],
}

const MANIFEST = {
  type: 'object',
  additionalProperties: false,
  required: ['component', 'files_written', 'base_requirements', 'ml_requirements', 'env_vars', 'new_tables', 'router_modules', 'celery_tasks', 'wire_into_main', 'tests', 'verify_commands', 'notes'],
  properties: {
    component: { type: 'string' },
    files_written: { type: 'array', items: { type: 'string' }, description: 'absolute paths actually created' },
    base_requirements: { type: 'array', items: { type: 'string' }, description: 'pip lines for the LEAN base image (light deps only)' },
    ml_requirements: { type: 'array', items: { type: 'string' }, description: 'pip lines for the OPTIONAL heavy GPU image' },
    env_vars: { type: 'array', items: { type: 'object', additionalProperties: false, required: ['name', 'default', 'desc'], properties: { name: { type: 'string' }, default: { type: 'string' }, desc: { type: 'string' } } } },
    new_tables: { type: 'array', items: { type: 'string' } },
    router_modules: { type: 'array', items: { type: 'string' }, description: 'dotted module paths exposing router to include under /api' },
    celery_tasks: { type: 'array', items: { type: 'string' } },
    wire_into_main: { type: 'array', items: { type: 'string' }, description: 'exact one-line calls to add to app.main' },
    tests: { type: 'array', items: { type: 'string' } },
    verify_commands: { type: 'array', items: { type: 'string' } },
    notes: { type: 'string' },
  },
}

const CONTRACT = [
  'You are extending an EXISTING, RUNNING FastAPI app at /var/www/ai-media-watch/backend (Python 3.12).',
  'ABSOLUTE RULES:',
  '- Produce REAL production-grade code. No placeholders, no pseudo-code, no TODO. Real client code against real APIs and libraries.',
  '- ADDITIVE ONLY. Do NOT edit existing files: app/config.py, app/main.py, app/models.py, app/pipeline.py, app/database.py, requirements.txt, docker-compose.yml, app/celery_app.py, app/tasks.py, existing app/routers files. Only CREATE new files at the paths you are told.',
  '- The base Docker image MUST keep building and booting. Therefore import ANY heavy or optional dependency LAZILY inside functions, wrapped in try/except ImportError. On missing dependency, missing API key or missing model, call app.capabilities.record(name, mode, reason) with mode set to fallback or disabled and return a graceful result. Never raise at import time. Never crash the app.',
  '- Capability helpers: from app.capabilities import has_module, env_flag, env, record. A provider is real only when its dependency AND its credential/model are present, otherwise fallback or disabled.',
  '- Heavy ML deps (torch, faster-whisper, paddleocr, paddlepaddle, ultralytics, insightface, onnxruntime) go in ml_requirements (optional GPU image). Light deps (spacy, scikit-learn, lightgbm, networkx, python-louvain, phonenumbers, python-stdnum, dnspython, python-whois, anthropic, google-api-python-client, youtube-transcript-api, telethon, prometheus-client, opentelemetry-sdk, opentelemetry-instrumentation-fastapi, opentelemetry-instrumentation-sqlalchemy, opentelemetry-exporter-otlp, python-jose[cryptography], passlib[bcrypt], slowapi, geoip2, sentry-sdk, joblib, scipy, pytest, pytesseract) go in base_requirements.',
  'EXISTING CONVENTIONS YOU MUST FOLLOW:',
  '- DB: from app.database import Base, SessionLocal, get_db, engine. Define new tables in your OWN new module(s) named app/models_COMPONENT.py importing Base. Do NOT alter existing tables; link with FK string refs like cases.id, videos.id, entities.id. Use SQLAlchemy 2.0 Mapped and mapped_column like app/models.py.',
  '- Existing models in app/models.py: Account, Video(id,title,platform,transcript,duration_seconds,views,account_id,campaign_id,source_id), Case(id,video_id,risk_score,confidence,category,timeline,ocr_evidence,detected_objects,risk_factors,recommendations,subtitles,audio_markers,indicators,analyst_verdict,assignee,status), Entity(id,type,value,risk), Campaign, CaseEntity(case_id,entity_id), CaseRelation, Source, ActivityEvent, Watchlist, Alert, Comment, AppSetting.',
  '- Provider modules go under app/providers/NAME.py and expose a function returning a plain dict or list plus a mode() function returning real or fallback. Do NOT modify pipeline.py; instead return in wire_into_main the exact snippet showing how pipeline.py should call your provider.',
  '- Routers: create app/routers/NAME.py exposing router = APIRouter(tags=[...]) with self-prefixed paths. The integrator includes them under /api. When a capability is unavailable, endpoints must return JSON like {status: disabled, reason: ...} with HTTP 200 or 503, never 500.',
  '- Read settings via app.capabilities.env and env_flag (os.getenv based). Document every env var in env_vars.',
  '- Tests: create pytest tests at backend/tests/test_COMPONENT.py that PASS without the optional deps installed (assert graceful fallback, and assert the real branch when monkeypatched). Guard DB usage.',
  '- Neo4j: from app.neo4j_client import session, is_available.',
  'Write every file with the Write tool, then return the manifest listing every absolute path you created.',
].join('\n')

const COMPONENTS = [
  { key: 'collectors-youtube', phase: 'Collectors', effort: 'medium', spec: [
    'Implement the YouTube collector with YouTube Data API v3 (google-api-python-client) plus transcripts via youtube-transcript-api.',
    'Create the SHARED collector infrastructure (only this agent creates these): app/collectors/__init__.py with a persist_raw(db, platform, kind, external_id, payload) helper and a create_video_case(db, normalized) helper that inserts an app.models Video and runs app.pipeline.analyze to create a Case (reuse logic similar to app/ingestion.py); app/models_collect.py with tables raw_payloads(id pk, platform, kind, external_id, payload JSON, fetched_at) and collected_videos(id pk, platform, external_id, account_handle, caption, url, metrics JSON, transcript, raw_payload_id FK->raw_payloads.id, ingested_at); app/routers/collectors.py exposing POST /collectors/youtube/run, POST /collectors/telegram/run, POST /collectors/instagram/run, POST /collectors/tiktok/run (importing run functions from app/collectors/telegram.py, instagram.py, tiktok.py defensively with try/except so missing modules degrade), GET /collectors/status, GET /collectors/raw/{id}.',
    'Create app/collectors/youtube.py exposing run(query, channel, max_results) that uses the real google API gated on YOUTUBE_API_KEY, persists raw JSON and normalized rows, creates a Source if missing and an ActivityEvent, and returns a summary. Fallback to disabled when no key.',
  ].join('\n') },
  { key: 'collectors-telegram', phase: 'Collectors', effort: 'medium', spec: [
    'Implement the Telegram collector with Telethon. Create ONLY app/collectors/telegram.py exposing run(channel, limit) returning a dict. Gated on TELEGRAM_API_ID and TELEGRAM_API_HASH (optional TELEGRAM_SESSION string session).',
    'Collect channel info, messages, media metadata, forwards, reactions. Persist raw via app.collectors.persist_raw and normalized entities. Lazy import telethon. Provide an async to sync wrapper using asyncio. Fallback disabled when creds missing. Do NOT create shared router or models. In notes, say: register telegram.run in app/routers/collectors.py.',
  ].join('\n') },
  { key: 'collectors-instagram', phase: 'Collectors', effort: 'medium', spec: [
    'Implement the Instagram collector. Create ONLY app/collectors/instagram.py exposing run(target, max_results).',
    'Primary path: Meta Graph API via httpx gated on IG_ACCESS_TOKEN and IG_BUSINESS_ID. Fallback path: Playwright (lazy import playwright.sync_api) for public profile, video, caption, hashtags, metrics when ENABLE_PLAYWRIGHT is true and a browser is installed. Persist raw plus normalized via app.collectors helpers. Graceful disabled otherwise. No shared files.',
  ].join('\n') },
  { key: 'collectors-tiktok', phase: 'Collectors', effort: 'medium', spec: [
    'Implement the TikTok collector. Create ONLY app/collectors/tiktok.py exposing run(query_or_user, max_results).',
    'Primary: TikTok Research API via httpx gated on TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET (OAuth client credentials). Fallback: Playwright scraper (lazy) when ENABLE_PLAYWRIGHT is true. Persist raw plus normalized via app.collectors helpers. Graceful disabled. No shared files.',
  ].join('\n') },
  { key: 'asr-whisper', phase: 'Perception', effort: 'medium', spec: [
    'Real speech to text. Create app/providers/asr.py exposing transcribe(media_path) returning a dict with keys transcript, segments (list of start,end,text,confidence), confidence, engine, and mode(). Use faster-whisper (CTranslate2) when installed with model from WHISPER_MODEL default large-v3 and device from WHISPER_DEVICE default auto; else openai-whisper if installed; else fallback returning empty transcript and mode fallback.',
    'Provide extract_audio(video_path) via ffmpeg subprocess (lazy, graceful). Create app/models_perception.py with table transcripts(id pk, video_id FK->videos.id, engine, language, transcript, segments JSON, confidence, created_at). ml_requirements: faster-whisper. Test asserts fallback path returns mode fallback.',
  ].join('\n') },
  { key: 'ocr-paddle', phase: 'Perception', effort: 'medium', spec: [
    'Real OCR. Create app/providers/ocr.py exposing run_ocr_image(image_path) returning a list of dicts with text, confidence, bbox [x,y,w,h], and mode(). Use PaddleOCR when installed (lang from OCR_LANG default en); else pytesseract image_to_data for text, conf and bbox; else fallback empty list.',
    'Create app/models_ocr.py with table ocr_results(id pk, case_id FK->cases.id, frame, text, confidence, bbox JSON, created_at). ml_requirements: paddleocr, paddlepaddle. base_requirements: pytesseract. Test asserts graceful empty fallback when nothing installed.',
  ].join('\n') },
  { key: 'detection-yolo', phase: 'Perception', effort: 'medium', spec: [
    'Real object detection plus face detection. Create app/providers/detection.py using ultralytics YOLOv11 (model from YOLO_MODEL default yolo11n.pt) exposing detect_objects_image(path) returning list of label, confidence, bbox and mode(); map COCO and custom classes to money, weapon, qr_code, crypto_logo, bank_card, document, phone, face.',
    'Create app/providers/faces.py using InsightFace buffalo_l exposing detect_faces(path) returning count and embeddings (list of float lists) and mode().',
    'Create app/models_detection.py with tables detections(id pk, case_id FK->cases.id, label, confidence, bbox JSON, frame, created_at) and faces(id pk, case_id FK->cases.id, embedding JSON, bbox JSON, det_score, created_at).',
    'Create app/routers/faces.py exposing POST /faces/search accepting an embedding or case_id and returning cosine-similar faces computed with numpy. ml_requirements: ultralytics, insightface, onnxruntime, opencv-python-headless. Lazy import everything. Fallback returns empty results.',
  ].join('\n') },
  { key: 'ner-spacy', phase: 'Reasoning', effort: 'medium', spec: [
    'Real entity extraction. Create app/providers/ner.py exposing extract_entities(text) returning a list of dicts type, value, span [start,end], source (spacy or regex or llm) and mode().',
    'Combine three real techniques: (1) spaCy en_core_web_sm for PERSON, ORG, GPE when installed; (2) high precision regex with real validation: phone via phonenumbers (E.164), crypto wallet (BTC, ETH 0x, TRON T), IBAN with mod-97 checksum (use python-stdnum), email, domain, social handle, bank card with Luhn check; (3) optional LLM extraction via app.providers.llm when ANTHROPIC_API_KEY is set.',
    'Also expose create_relationships(db, case_id, entities) that upserts app.models.Entity and CaseEntity. base_requirements: spacy, phonenumbers, python-stdnum. In notes say: add the line python -m spacy download en_core_web_sm to the base Dockerfile. Tests must really validate Luhn and IBAN mod-97 and phone parsing offline.',
  ].join('\n') },
  { key: 'risk-ml', phase: 'Reasoning', effort: 'high', spec: [
    'Hybrid risk engine keeping existing rule weights AND adding an ML layer. Create app/ml/__init__.py and app/ml/risk_model.py with: feature_vector(case_ctx) computing NLP features (hashing vectorizer over transcript), metadata (views, likes, account age days, engagement ratios), graph centrality (networkx degree and pagerank over CaseEntity links), watchlist match count, repeated wallet and repeated phone counts; train(db) building a frame from existing Cases with label 1 when analyst_verdict is confirmed or escalated else 0, training LightGBM when installed else sklearn GradientBoostingClassifier, persisting to MODEL_DIR default /app/models/risk_gbm.joblib via joblib and returning metrics; predict(case_ctx) returning ml_score 0-100 and contributing_factors; hybrid_score(rule_score, ml_score) returning a blended 0-100.',
    'Create app/routers/risk.py exposing POST /risk/train, GET /risk/model-info, POST /risk/score/{case_id}. Create app/models_ml.py with table risk_scores(id pk, case_id FK->cases.id, rule_score, ml_score, final_score, factors JSON, model_version, created_at). base_requirements: scikit-learn, lightgbm, networkx, joblib, scipy. Must run with sklearn when lightgbm absent. Tests train on a tiny synthetic dataframe and assert predict returns a value within 0 to 100.',
  ].join('\n') },
  { key: 'graph-intel', phase: 'Reasoning', effort: 'high', spec: [
    'Extend Neo4j graph intelligence. Create app/graph_intel.py exposing build_typed_graph(db) that MERGEs typed nodes Person, Account, Wallet, Phone, Domain, Email, Campaign, Video, Channel, Case and relationships OWNS, USES, APPEARS_IN, MENTIONS, CONNECTED_TO, PART_OF from the relational store into Neo4j; plus shortest_path(source,target), communities(), centrality(), suspicious_clusters() (accounts sharing wallets or phones).',
    'Use Neo4j GDS Louvain and pageRank when available, otherwise compute on an in-memory networkx graph built from Postgres (this is fully real, not fake). All Neo4j access via app.neo4j_client.session.',
    'Create app/routers/graph_intel.py exposing GET /graph/shortest-path, GET /graph/communities, GET /graph/centrality, GET /graph/clusters, POST /graph/rebuild. base_requirements: networkx, python-louvain. Tests build a small networkx graph and assert pagerank and community detection produce output.',
  ].join('\n') },
  { key: 'copilot-claude', phase: 'Reasoning', effort: 'high', spec: [
    'Real Copilot with Anthropic Claude plus RAG plus tool use. Create app/providers/llm.py: a thin Anthropic client wrapper exposing complete(system, messages, tools) gated on ANTHROPIC_API_KEY with model from COPILOT_MODEL default claude-sonnet-4-6, lazy import anthropic.',
    'Create app/copilot_rag.py: retrieval over case, entities, graph neighbors (via app.graph_intel), campaign, alerts, transcript and ocr_results returning evidence chunks each with an id and a ref.',
    'Create app/routers/copilot_v2.py exposing POST /copilot/v2 accepting message and case_id, running a Claude tool-use loop with tools search_cases, search_entities, search_graph, get_campaign, get_alerts each backed by REAL DB queries. The model must answer only from retrieved evidence and return citations as a list of label and ref. System prompt forbids fabrication and requires citations. When ANTHROPIC_API_KEY is missing, return a grounded rule-based answer with mode fallback (reuse logic similar to app/routers/copilot.py).',
    'base_requirements: anthropic. Tests monkeypatch the anthropic client to assert the tool loop and citation extraction, and assert graceful fallback without the key.',
  ].join('\n') },
  { key: 'enrichment-real', phase: 'Platform', effort: 'medium', spec: [
    'Real entity enrichment with persisted history. Create app/enrichment/__init__.py; app/enrichment/domains.py (WHOIS via python-whois, RDAP via httpx, DNS via dnspython, SSL certificate via stdlib ssl and socket); app/enrichment/crypto.py (BTC via Blockchair or Blockchain.com, ETH via Etherscan gated on ETHERSCAN_API_KEY, TRON via Tronscan, using httpx, returning balance, tx count, first seen, labels); app/enrichment/telegram_meta.py (Telethon channel metadata, gated).',
    'Create app/models_enrich.py with table enrichment_history(id pk, entity_id FK->entities.id, kind, source, data JSON, created_at). Create app/routers/enrichment.py exposing POST /enrichment/{entity_id}/refresh and GET /enrichment/{entity_id}. Every network call has a timeout and try/except returning {status: unavailable}; never fabricate data. Cache results in enrichment_history. base_requirements: python-whois, dnspython. Tests parse a sample SSL cert dict and DNS answer with mocks, and assert offline returns unavailable rather than fake data.',
  ].join('\n') },
  { key: 'geo-real', phase: 'Platform', effort: 'medium', spec: [
    'Real geo intelligence. Create app/providers/geo.py exposing geocode_phone(number) returning lat, lng, country, region using the phonenumbers library (offline region) plus a bundled centroid lookup; geocode_ip(ip) using MaxMind GeoLite2 via geoip2 when GEOIP_DB_PATH is set; geocode_domain(domain) resolving an A record via dnspython then geocode_ip.',
    'Create app/data/region_centroids.json with about 60 country and region centroids (ISO code to lat,lng,name) that you populate with real approximate coordinates. Create app/routers/geo_intel.py exposing POST /geo/resolve accepting type and value. base_requirements: phonenumbers, geoip2, dnspython. The phonenumbers path is fully offline and REAL: the test must assert geocode_phone for a UK number resolves to the United Kingdom with sane coordinates from your centroids file.',
  ].join('\n') },
  { key: 'observability', phase: 'Platform', effort: 'medium', spec: [
    'Observability. Create app/observability.py exposing instrument(app) that mounts prometheus_client metrics at /metrics with Histograms ingestion_latency_seconds and ai_stage_latency_seconds labelled by stage (asr, ocr, detection, ner, risk) and ocr_latency_seconds, a Gauge celery_queue_depth, and a Counter collector_failures_total; adds OpenTelemetry FastAPI and SQLAlchemy instrumentation when OTEL_EXPORTER_OTLP_ENDPOINT is set (lazy); initializes Sentry when SENTRY_DSN is set. Also expose a context manager track(stage) used to time AI stages.',
    'Create deploy/observability/prometheus.yml and deploy/observability/grafana-dashboard.json. base_requirements: prometheus-client, opentelemetry-sdk, opentelemetry-instrumentation-fastapi, opentelemetry-instrumentation-sqlalchemy, opentelemetry-exporter-otlp, sentry-sdk. wire_into_main must include: from app.observability import instrument and instrument(app). Test asserts /metrics renders on a dummy FastAPI app after instrument.',
  ].join('\n') },
  { key: 'security', phase: 'Platform', effort: 'high', spec: [
    'Security layer that is OPT-IN via AUTH_ENABLED default false so the existing frontend keeps working. Create app/security/__init__.py; app/security/models.py with tables users(id pk, email unique, hashed_password, role, is_active, created_at), audit_logs(id pk, actor, action, resource, ip, detail JSON, created_at), refresh_tokens(id pk, user_id FK->users.id, token, expires_at, revoked); app/security/auth.py with passlib bcrypt hashing, python-jose JWT access and refresh tokens, get_current_user dependency and require_role(*roles) RBAC dependency, where when AUTH_ENABLED is false the dependencies return a synthetic admin principal so nothing breaks; app/security/audit.py with write_audit helper and a middleware that logs mutating requests; app/security/pii.py with mask_pii(text) masking phone, email, card and wallet; app/security/ratelimit.py with a slowapi Limiter keyed on remote address using REDIS_URL storage.',
    'Create app/routers/auth.py exposing POST /auth/register, POST /auth/login returning tokens, POST /auth/refresh, GET /auth/me, POST /auth/seed-admin creating an admin from ADMIN_EMAIL and ADMIN_PASSWORD. Create app/routers/gdpr.py exposing POST /gdpr/delete performing cascading anonymization for a subject and GET /gdpr/export returning a subject data bundle.',
    'base_requirements: python-jose[cryptography], passlib[bcrypt], slowapi. env_vars: JWT_SECRET, AUTH_ENABLED, ADMIN_EMAIL, ADMIN_PASSWORD, ACCESS_TTL_MIN, REFRESH_TTL_DAYS. wire_into_main lists the middleware and limiter registration lines. Tests: register and login JWT roundtrip, RBAC denies a viewer, pii masking, all passing without AUTH_ENABLED set.',
  ].join('\n') },
]

phase('Collectors')
log('Productionizing ' + COMPONENTS.length + ' components in parallel (additive, capability-gated, lazy-loaded).')

const results = await parallel(
  COMPONENTS.map((c) => () =>
    agent(
      CONTRACT + '\n\n=== COMPONENT: ' + c.key + ' ===\n' + c.spec + '\n\nWrite all files now with the Write tool (real code), then return the manifest. Do not edit existing files. Lazy import heavy deps. Never break boot.',
      { label: c.key, phase: c.phase, effort: c.effort, schema: MANIFEST }
    ).then((m) => ({ key: c.key, manifest: m }))
  )
)

const ok = results.filter(Boolean)
phase('Platform')
log('Completed ' + ok.length + '/' + COMPONENTS.length + ' components.')

const uniq = (xs) => [...new Set(xs)]
const agg = {
  components: ok.map((r) => r.key),
  base_requirements: uniq(ok.flatMap((r) => (r.manifest && r.manifest.base_requirements) || [])).sort(),
  ml_requirements: uniq(ok.flatMap((r) => (r.manifest && r.manifest.ml_requirements) || [])).sort(),
  router_modules: uniq(ok.flatMap((r) => (r.manifest && r.manifest.router_modules) || [])),
  new_tables: uniq(ok.flatMap((r) => (r.manifest && r.manifest.new_tables) || [])),
  wire_into_main: uniq(ok.flatMap((r) => (r.manifest && r.manifest.wire_into_main) || [])),
  env_vars: ok.flatMap((r) => (r.manifest && r.manifest.env_vars) || []),
  celery_tasks: uniq(ok.flatMap((r) => (r.manifest && r.manifest.celery_tasks) || [])),
  tests: ok.flatMap((r) => (r.manifest && r.manifest.tests) || []),
  files: ok.flatMap((r) => (r.manifest && r.manifest.files_written) || []),
  verify_commands: ok.flatMap((r) => (r.manifest && r.manifest.verify_commands) || []),
  per_component: ok.map((r) => ({ key: r.key, notes: r.manifest && r.manifest.notes, files: r.manifest && r.manifest.files_written })),
}
return agg

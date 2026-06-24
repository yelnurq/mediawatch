export const meta = {
  name: 'amw-palantir-upgrade',
  description: 'Russian localization + OpenAI intelligence features (Palantir/Chainalysis-grade) — additive upgrade',
  phases: [
    { title: 'Backend-AI' },
    { title: 'Frontend-Core' },
    { title: 'Frontend-Pages' },
  ],
}

const MANIFEST = {
  type: 'object',
  additionalProperties: false,
  required: ['component', 'files_written', 'router_modules', 'new_tables', 'wire_into_main', 'notes'],
  properties: {
    component: { type: 'string' },
    files_written: { type: 'array', items: { type: 'string' } },
    router_modules: { type: 'array', items: { type: 'string' } },
    new_tables: { type: 'array', items: { type: 'string' } },
    wire_into_main: { type: 'array', items: { type: 'string' } },
    notes: { type: 'string' },
  },
}

const API = [
  'EXISTING API (all under /api): /dashboard; /cases (q,category,platform,status,min_risk,sort,page,page_size); /cases/facets; /cases/{id}; /cases/export.csv; /cases/{id}/review (POST verdict,assignee); /cases/{id}/activity; /cases/{id}/comments (GET,POST); /queue?verdict=; /threats; /campaigns; /campaigns/{id}; /entities?type=&q=; /entities/{id}; /accounts?q=; /accounts/{id}; /graph?limit=&case_id=; /geo; /copilot (POST message,case_id); /reports/{id}.pdf; /sources; /ingest/run (POST); /activity; /watchlists (GET,POST); /watchlists/{id}/toggle; /alerts; /alerts/read-all; /patterns; /analytics; /system/health; /system/config (GET,POST); /system/capabilities; /risk/train; /risk/score/{id}; /graph/centrality; /graph/communities; /graph/clusters; /ner/extract (POST text); /enrichment/{entity_id}.',
  'NEW API created by the Backend-AI agents in THIS run (frontend may call them; they return a `mode` field real|fallback and always work): POST /ai/investigator {case_id, message} -> {reply, citations:[{label,ref}], mode}; GET /ai/executive-summary/{case_id} -> {summary, mode}; GET /ai/forecast/{case_id} -> {reach_7d, reach_30d, current_views, narrative, mode}; GET /cases/{id}/manipulation -> {index:0-100, breakdown:[{factor,score}], mode}; GET /cases/{id}/comments-analysis -> {engagement:"low|medium|high", probability:0-100, signals:{intent_to_pay,trust,deception,engagement}, sample_comments:[{text,label}], mode}; GET /cases/{id}/damage -> {level:"low|medium|high|critical", score:0-100, factors:[{label,value}]}; GET /cases/{id}/scheme-timeline -> {events:[{date,title,detail}]}; GET /cases/{id}/similar -> {items:[{case_id,title,category,risk_score,similarity,reason}], engine}; GET /networks -> {items:[network...]}; GET /networks/{id} -> {id,name,category,risk,reach,account_count,video_count,telegram:[],websites:[],wallets:[],accounts:[],videos:[],timeline:[{date,title,detail}], explanation}.',
].join('\n')

const CONTRACT_BASE = [
  'Project: AI Media Watch at /var/www/ai-media-watch. RUNNING system — additive-only, never break it. docker compose up --build must stay green.',
  'Goal: Palantir Gotham / Chainalysis / IBM i2 grade fraud-network investigation platform. The object of analysis is the FRAUD SCHEME, not a video.',
  API,
].join('\n')

const CONTRACT_BACKEND = [
  CONTRACT_BASE,
  'BACKEND RULES (Python 3.12, FastAPI):',
  '- Do NOT edit existing files (app/main.py, app/config.py, app/models.py, app/pipeline.py, requirements.txt, docker-compose.yml, existing routers). Create NEW files only.',
  '- LLM: from app.providers import openai_llm. Use openai_llm.chat(system_ru, user_ru) -> {text, mode}; openai_llm.embed(texts) -> {vectors, mode}. When mode != "real" (no OPENAI_API_KEY), you MUST return a deterministic Russian fallback computed from the case data — never fail, never fabricate beyond the data. All system/user prompts in RUSSIAN; all responses to users in RUSSIAN.',
  '- DB: from app.database import get_db, SessionLocal, Base. Models: app.models (Case, Video, Account, Entity, Campaign, CaseEntity, CaseRelation, Source, ActivityEvent, Watchlist, Alert, Comment). Reuse them. New tables go in app/models_intel.py importing Base (do not alter existing tables).',
  '- Routers: create app/routers/NAME.py exposing router = APIRouter(tags=[...]) with self-prefixed paths; integrator includes under /api. Endpoints must be robust (try/except -> graceful JSON, HTTP 200).',
  '- Keep deterministic Russian fallbacks rich and useful (they are the default in this environment since no key is set).',
  'Write all files with Write, then return the manifest.',
].join('\n')

const CONTRACT_FRONTEND = [
  CONTRACT_BASE,
  'FRONTEND RULES (Next.js 15 App Router, TypeScript, Tailwind, framer-motion, recharts, reactflow):',
  '- EDIT the specified existing page file(s) IN PLACE (Read first, then Edit/Write). Translate EVERY user-visible English string to natural, professional Russian (enterprise SOC tone).',
  '- Import helpers: import { cat, sev, stat, verdict, etype, damage, engagement, UI } from "@/lib/i18n". Display category/severity/status/analyst_verdict/entity-type via cat()/sev()/stat()/verdict()/etype() so the underlying English VALUES still go to the API (never translate values sent in requests, route paths, query params, prop names, or object keys).',
  '- Do NOT change data-fetching logic, endpoints, or component contracts except to ADD new fetches/sections. Keep TypeScript COMPILING (no type errors). Use existing components: Card/CardHeader/CardTitle/CardContent (@/components/ui/card), Badge/SeverityBadge (@/components/ui/badge), Button (@/components/ui/button), Input/Select (@/components/ui/input), Skeleton/CardSkeleton/TableSkeleton (@/components/ui/skeleton), EmptyState/ErrorState (@/components/ui/empty), RiskPill/StatPill/KpiCard/CaseListItem (@/components/widgets), PageHeader (@/components/page-header), useApi/apiPost/apiGet/reportUrl (@/lib/api), format helpers (@/lib/format).',
  '- Design: dark enterprise (#0b1220 bg, #111827 cards, #1f2937 borders, accent #38bdf8, success #10b981, warning #f59e0b, danger #ef4444). Use glass panels (border border-border bg-card/80 backdrop-blur-sm shadow-card), framer-motion entrance animations, loading skeletons, and empty states. Make it look like a multi-million-dollar product.',
  '- For NEW AI sections, fetch the new endpoints; if the response mode is "fallback" still render the result normally (it is real data-derived). Show a subtle "ИИ" / "OpenAI" chip where AI-generated.',
  'Read the file(s), apply edits, then return the manifest (files_written).',
].join('\n')

const COMPONENTS = [
  // ---------- Backend AI ----------
  { key: 'ai-investigator', phase: 'Backend-AI', effort: 'high', kind: 'backend', spec: [
    'Create app/routers/ai.py and app/ai_intel.py.',
    'POST /ai/investigator {case_id, message}: build a Russian system prompt instructing a financial-crime investigator persona to answer ONLY from provided evidence and cite case id; gather evidence from DB (case summary, verdict, category, risk, breakdown, entities via CaseEntity+Entity, campaign, recommendations, transcript) and pass to openai_llm.chat. Return {reply, citations:[{label,ref}], mode}. Fallback (no key): compose a grounded Russian answer from the evidence (reuse style of existing app/routers/copilot.py but IN RUSSIAN).',
    'GET /ai/executive-summary/{case_id}: Russian executive summary, MAX 10 sentences, sections: краткое описание угрозы, ключевые риски, связанные сущности, рекомендации. openai_llm.chat with RU prompt; fallback builds it deterministically from case fields.',
    'GET /ai/forecast/{case_id}: project reach. Compute a deterministic growth model from current views + engagement + days since publish (e.g. logistic/compounded daily growth); reach_7d and reach_30d integers; narrative in Russian (LLM-enhanced if key, else templated). Return {current_views, reach_7d, reach_30d, narrative, mode}.',
  ].join('\n') },
  { key: 'case-intel', phase: 'Backend-AI', effort: 'high', kind: 'backend', spec: [
    'Create app/routers/case_intel.py and app/intel_metrics.py.',
    'GET /cases/{id}/manipulation: Manipulation Index 0-100 from transcript + indicators. Score five factors (срочность/urgency, давление/pressure, обещания дохода/income-promises, FOMO, эмоциональные триггеры/emotional-triggers) via Russian+English keyword lexicons and the case indicators; weighted sum -> index. Return {index, breakdown:[{factor(RU label),score}], mode}. (LLM optional refine.)',
    'GET /cases/{id}/comments-analysis: synthesize 6-10 DETERMINISTIC plausible viewer comments for the case (seeded by case id; mix of believers, askers ("как вступить?", "куда переводить?"), skeptics) in Russian; analyze them for intent_to_pay, trust, deception, engagement (0-100 each) heuristically (+LLM optional); derive engagement level low|medium|high and probability 0-100. Return {engagement, probability, signals, sample_comments:[{text,label}], mode}.',
    'GET /cases/{id}/damage: potential damage. Inputs: video.views, linked accounts count, linked entity (contacts) count, engagement proxy. Compute score 0-100 and level low|medium|high|critical with thresholds. Return {level, score, factors:[{label(RU),value}]}.',
    'GET /cases/{id}/scheme-timeline: build a Russian chronology of the scheme from real data: video.publish_date (Первое видео), entity first_seen per type (Появился Telegram / Запущен сайт / Добавлен кошелёк), campaign.first_seen (Сформирована сеть), a synthetic growth spike near latest date (Резкий рост просмотров). Return {events:[{date ISO, title RU, detail RU}]} sorted by date.',
  ].join('\n') },
  { key: 'similar-embeddings', phase: 'Backend-AI', effort: 'medium', kind: 'backend', spec: [
    'Create app/routers/similar.py, app/intel_embeddings.py, app/models_intel.py (table case_embeddings(id pk, case_id FK->cases.id unique, vector JSON, model, dim, created_at)).',
    'GET /cases/{id}/similar: return top-6 similar cases by cosine similarity of OpenAI embeddings of a case "document" (category + summary + transcript + entity values). build_embeddings(db) computes+persists embeddings via openai_llm.embed for all cases lacking one. When embeddings unavailable (no key), FALL BACK to a deterministic similarity from shared entities + same category + risk proximity (reuse/extend app.models CaseRelation if present). Return {items:[{case_id,title,category,risk_score,similarity,reason}], engine:"openai-embeddings"|"heuristic"}.',
    'Add POST /similar/rebuild to (re)build embeddings.',
  ].join('\n') },
  { key: 'networks', phase: 'Backend-AI', effort: 'medium', kind: 'backend', spec: [
    'Create app/routers/networks.py exposing the Campaign as a "Мошенническая сеть" with enriched profile.',
    'GET /networks: list campaigns with account_count, video_count, entity counts by type, risk, estimated_reach.',
    'GET /networks/{id}: full profile — name, category, risk, estimated_reach (охват), accounts (list), videos (list), telegram[], websites[], wallets[], phones[], emails[] (entity values grouped by type across the campaign cases), explanation, and timeline:[{date,title,detail}] (network evolution from first video, first telegram, first website, first wallet, referral pattern indicator, growth). Reuse queries like app/routers/campaigns.py. Do NOT edit campaigns.py.',
  ].join('\n') },

  // ---------- Frontend core ----------
  { key: 'fe-dashboard', phase: 'Frontend-Core', effort: 'high', kind: 'frontend', spec: [
    'Localize app/page.tsx (Командный центр) fully to Russian. Translate KPI labels by kpi.key via a local map {videos:"Проанализировано видео", high_risk:"Кейсы высокого риска", critical:"Критические кейсы", active:"Активные расследования", networks:"Мошеннические сети", accounts:"Подозрительные аккаунты", entities:"Извлечённые сущности", reach:"Охват аудитории"}. Translate chart titles (Динамика угроз, Распределение риска, Категории мошенничества, Дневная активность) and widget headers (Критические оповещения, Недавние кейсы, Растущие угрозы, Топ аккаунтов по риску). Use cat()/sev() for displayed values. Header title "Командный центр", subtitle Russian. Add a thin top "глобальная сводка угроз" strip (e.g. uровень угрозы) if easy.',
  ].join('\n') },
  { key: 'fe-case', phase: 'Frontend-Core', effort: 'high', kind: 'frontend', spec: [
    'This is the CENTERPIECE. Fully localize app/cases/[id]/page.tsx to Russian and ADD the new intelligence sections. Keep existing sections (verdict, risk breakdown, timeline frame viewer, OCR, audio, subtitles, objects, transcript, entities, related, recommendations, review bar, comments) but translate them.',
    'ADD: (1) "Индекс манипуляции" — fetch /cases/{id}/manipulation; show a big number 0-100 next to Risk with a 5-factor mini-breakdown (срочность, давление, обещания дохода, FOMO, эмоц. триггеры) as small bars. Display "Риск: 94 / Индекс манипуляции: 87" style.',
    '(2) "Анализ комментариев" card — fetch /cases/{id}/comments-analysis; show "Вероятность вовлечения аудитории: Низкая/Средняя/Высокая" with a colored gauge, signal bars (намерение перевести деньги, доверие, обман, вовлечённость) and 3-4 sample comments.',
    '(3) "Оценка потенциального ущерба" — fetch /cases/{id}/damage; badge Низкий/Средний/Высокий/Критический + factor list.',
    '(4) "Хронология схемы" — fetch /cases/{id}/scheme-timeline; vertical timeline (dot + date + title + detail) in Russian.',
    '(5) "Прогноз роста угрозы" — fetch /ai/forecast/{id}; show Ожидаемый охват через 7 дней / 30 дней (compact numbers) + narrative.',
    '(6) Replace the related-cases panel data source with /cases/{id}/similar (Похожие расследования + % сходства).',
    '(7) "AI Executive Summary" button "Сформировать сводку" -> GET /ai/executive-summary/{id}; render result in a glass panel with an "OpenAI" chip and a loading state.',
    '(8) "ИИ-следователь" RIGHT-SIDE PANEL (toggle button "ИИ-следователь"): a slide-in chat (framer-motion) with starter questions in Russian (Почему кейс подозрительный? / Какие доказательства самые важные? / Какие сущности связаны? / Какие действия рекомендуются? / Почему риск высокий?). POST /ai/investigator {case_id, message}; render messages + citations as clickable chips; show typing indicator. Reuse styling from app/copilot/page.tsx but as a docked right panel.',
    'Keep the page COMPILING; new sections must handle loading + missing data gracefully.',
  ].join('\n') },
  { key: 'fe-graph', phase: 'Frontend-Core', effort: 'high', kind: 'frontend', spec: [
    'Upgrade app/graph/page.tsx into the platform centerpiece "Граф связей" (fully Russian). Keep reactflow. ADD: (a) node-type filter toggles (Аккаунт, Видео, Кейс, Telegram, Сайт, Кошелёк, Телефон, Email) that show/hide node types; (b) a search box that highlights/zooms matching nodes by label; (c) click a node to FOCUS: dim the rest, highlight the node and its direct neighbors + connecting edges; (d) a richer layout: cluster nodes by type into columns/rings with more spacing and curved animated edges for high-risk links; (e) a legend and a small stats bar (узлов/связей). Risk-color the case/video nodes. Keep it performant for ~200 nodes.',
  ].join('\n') },

  // ---------- Frontend pages (localize + light enhancements) ----------
  { key: 'fe-threats', phase: 'Frontend-Pages', effort: 'medium', kind: 'frontend', spec: [
    'Rework app/threats/page.tsx into "Центр анализа угроз" (Russian). Keep existing data from /threats and ADD these blocks using existing data + /accounts (top risk) + /entities?type=telegram (top telegram): "Новые угрозы за 24 часа" (recent emerging/new campaigns), "Самые быстрорастущие схемы" (rapidly_growing), "Топ подозрительных аккаунтов" (from /accounts sorted by avg_risk), "Топ Telegram-каналов" (from /entities?type=telegram sorted by risk). SOC dashboard look: big alert tiles, pulsing live chip, trending keywords as Russian tag cloud. Translate everything.',
  ].join('\n') },
  { key: 'fe-networks', phase: 'Frontend-Pages', effort: 'medium', kind: 'frontend', spec: [
    'Localize app/campaigns/page.tsx and app/campaigns/[id]/page.tsx to Russian as "Мошеннические сети" / "Профиль мошеннической сети". Prefer the new /networks and /networks/{id} endpoints (fall back to /campaigns and /campaigns/{id} if a field is missing). Detail page must show: Название сети, Количество аккаунтов, Количество видео, Telegram[], Сайты[], Кошельки[], Общий риск, Охват аудитории, AI explanation, and a network "Хронология" timeline (from /networks/{id}.timeline). Enterprise cards.',
  ].join('\n') },
  { key: 'fe-entities', phase: 'Frontend-Pages', effort: 'medium', kind: 'frontend', spec: [
    'Localize app/entities/page.tsx and app/entities/[id]/page.tsx to Russian. On the detail page ADD a "Граф связей" mini-visualization: embed a small reactflow (or reuse a compact node/edge view) built from the entity, its linked cases and linked accounts, OR link prominently to /graph. Show Количество кейсов, Количество связей, Количество аккаунтов, Уровень риска. Keep the enrichment panel (translate "Внешнее обогащение"). Use etype() for type labels.',
  ].join('\n') },
  { key: 'fe-accounts', phase: 'Frontend-Pages', effort: 'low', kind: 'frontend', spec: [
    'Localize app/accounts/page.tsx and app/accounts/[id]/page.tsx fully to Russian (Аккаунты / профиль аккаунта). Use cat()/sev(). Translate chart titles (Риск во времени, Топ категорий, Хронология активности) and stat labels (Подписчики, Средний риск, Видео, Кейсы, Сети).',
  ].join('\n') },
  { key: 'fe-investigations', phase: 'Frontend-Pages', effort: 'medium', kind: 'frontend', spec: [
    'Localize app/investigations/page.tsx to Russian ("Лента расследований"): filter labels (Поиск, Категория, Платформа, Статус, Мин. риск), table headers (ID кейса, Риск, Категория, Платформа, Просмотры, Статус, Приоритет, Давность), bulk-action buttons (Подтвердить/Эскалировать/Отклонить/Очистить), pagination (Назад/Вперёд, "Страница X из Y"), Export CSV -> "Экспорт CSV". Use cat()/sev()/stat() for cell values. Keep all filter/sort/select logic and API values unchanged.',
  ].join('\n') },
  { key: 'fe-queue', phase: 'Frontend-Pages', effort: 'low', kind: 'frontend', spec: [
    'Localize app/queue/page.tsx to Russian ("Очередь проверки"): tabs (Не проверено/Подтверждено/Эскалировано/Отклонено/Все via verdict()), action buttons, empty state, card fields. Keep verdict VALUES sent to API in English.',
  ].join('\n') },
  { key: 'fe-watchlists', phase: 'Frontend-Pages', effort: 'low', kind: 'frontend', spec: [
    'Localize app/watchlists/page.tsx to Russian ("Списки наблюдения и оповещения"): add-term form (Добавить термин, types Ключевое слово/Кошелёк/Telegram/Домен/Категория, severities), table, alert feed (Лента оповещений, Отметить все прочитанными). Keep type/severity VALUES unchanged.',
  ].join('\n') },
  { key: 'fe-collection', phase: 'Frontend-Pages', effort: 'low', kind: 'frontend', spec: [
    'Localize app/collection/page.tsx to Russian ("Непрерывный сбор данных"): stats (Активные коллекторы, Собрано видео, Помечено, Автосбор), "Запустить сбор сейчас" button, collectors list (Пауза/Возобновить, "собрано", "помечено", "последний запуск"), "Активность в реальном времени". Keep logic.',
  ].join('\n') },
  { key: 'fe-analytics', phase: 'Frontend-Pages', effort: 'low', kind: 'frontend', spec: [
    'Localize app/analytics/page.tsx to Russian ("Аналитика обнаружения"): KPI labels (Средний риск, Средняя уверенность, Доля проверенных, События сбора), chart titles (Средний вклад каналов, Воронка триажа, Вердикты аналитика, Категория × Серьёзность, Риск vs Уверенность, Пропускная способность источников). Use cat()/sev()/verdict() for labels.',
  ].join('\n') },
  { key: 'fe-patterns', phase: 'Frontend-Pages', effort: 'low', kind: 'frontend', spec: [
    'Localize app/patterns/page.tsx to Russian ("Паттерны обнаружения"): card fields (Покрытие кейсов, channel/severity labels via sev()), translate pattern category labels via cat(). Keep pattern ids/values unchanged.',
  ].join('\n') },
  { key: 'fe-settings-copilot-geo', phase: 'Frontend-Pages', effort: 'medium', kind: 'frontend', spec: [
    'Localize THREE files to Russian:',
    '1) app/settings/page.tsx ("Система и настройки"): service health (Состояние сервисов, статусы), Collection toggle (Автономный сбор), Risk Engine Weights (Веса риск-движка), severity bands. ',
    '2) app/copilot/page.tsx ("ИИ-следователь"): translate UI; starter questions in Russian; keep POST /copilot logic but ALSO try POST /ai/investigator first (OpenAI) and fall back to /copilot — i.e., call /ai/investigator and if it errors use existing /copilot. Header/labels Russian.',
    '3) app/geo/page.tsx ("Гео-разведка"): titles (Карта угроз, Кейсы по странам, Топ городов), tooltip labels (кейсов, средний риск, критических). Keep map logic.',
  ].join('\n') },
]

phase('Backend-AI')
log('Palantir upgrade: ' + COMPONENTS.length + ' components (4 backend AI + frontend localization & features).')

const results = await parallel(
  COMPONENTS.map((c) => () =>
    agent(
      (c.kind === 'backend' ? CONTRACT_BACKEND : CONTRACT_FRONTEND) +
        '\n\n=== COMPONENT: ' + c.key + ' ===\n' + c.spec +
        '\n\nApply now. Be thorough and production-grade. Russian everywhere user-facing. Keep it compiling and never break existing behavior. Then return the manifest.',
      { label: c.key, phase: c.phase, effort: c.effort, schema: MANIFEST }
    ).then((m) => ({ key: c.key, manifest: m }))
  )
)

const ok = results.filter(Boolean)
const uniq = (xs) => [...new Set(xs)]
return {
  components: ok.map((r) => r.key),
  router_modules: uniq(ok.flatMap((r) => (r.manifest && r.manifest.router_modules) || [])),
  new_tables: uniq(ok.flatMap((r) => (r.manifest && r.manifest.new_tables) || [])),
  wire_into_main: uniq(ok.flatMap((r) => (r.manifest && r.manifest.wire_into_main) || [])),
  files: ok.flatMap((r) => (r.manifest && r.manifest.files_written) || []),
  per_component: ok.map((r) => ({ key: r.key, notes: r.manifest && r.manifest.notes })),
}

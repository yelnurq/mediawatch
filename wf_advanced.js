export const meta = {
  name: 'amw-advanced',
  description: 'Media upload+Vision, live SSE+platform AI analyst, case-management+auth UI, auto-networks+monitors+IOC export',
  phases: [{ title: 'Backend' }, { title: 'Frontend' }],
}

const MANIFEST = {
  type: 'object', additionalProperties: false,
  required: ['component', 'files_written', 'router_modules', 'new_tables', 'nav', 'notes'],
  properties: {
    component: { type: 'string' },
    files_written: { type: 'array', items: { type: 'string' } },
    router_modules: { type: 'array', items: { type: 'string' } },
    new_tables: { type: 'array', items: { type: 'string' } },
    nav: { type: 'array', items: { type: 'string' }, description: 'suggested nav entries: href|label' },
    notes: { type: 'string' },
  },
}

const BASE = [
  'Проект AI Media Watch, /var/www/ai-media-watch. РАБОТАЮЩАЯ система — только additive, ничего не ломать. Весь UI на русском.',
  'docker compose up --build должен оставаться зелёным. Тяжёлые/опциональные зависимости импортировать лениво в функциях с try/except.',
  'EXISTING /api: /dashboard /cases(+/{id},/facets,/export.csv,/{id}/review,/{id}/status,/{id}/activity,/{id}/comments) /queue /threats /campaigns(+/{id}) /networks(+/{id}) /entities(+/{id}) /accounts(+/{id}) /graph /geo /copilot /reports/{id}.pdf /sources /ingest/run /activity /watchlists(+/{id}/toggle) /alerts(+/read-all) /patterns /analytics /system/{health,config,capabilities} /risk/{train,score} /ner/extract /manual/{account,post} /ai/{investigator,executive-summary/{id},forecast/{id}} /cases/{id}/{manipulation,comments-analysis,damage,scheme-timeline,similar} /stream(SSE) /auth/{register,login,refresh,me,seed-admin} /gdpr/{delete,export}.',
]

const BACKEND = [
  ...BASE,
  'BACKEND (Python 3.12, FastAPI). Создавать ТОЛЬКО новые файлы. НЕ редактировать: app/main.py, app/config.py, app/models.py, app/pipeline.py, requirements.txt, docker-compose.yml, существующие роутеры.',
  'БД: from app.database import get_db, SessionLocal, Base. Модели: app.models (Case,Video,Account,Entity,Campaign,CaseEntity,CaseRelation,Source,ActivityEvent,Watchlist,Alert,Comment). Новые таблицы — в app/models_ops.py (import Base), не трогая существующие.',
  'LLM: from app.providers import openai_llm (chat(system,user)->{text,mode}); Vision: from app.providers import vision (analyze_image(bytes,mime)->{ocr_text,objects,manipulation_notes,transcript_like,mode}; transcribe_audio(bytes,filename)->{text,mode}). При mode!=real — детерминированный РУССКИЙ fallback. Все промпты и ответы на русском.',
  'Роутер: app/routers/NAME.py с router=APIRouter(tags=[...]) и self-prefixed путями; интегратор подключит под /api. Любые ошибки -> graceful JSON (HTTP 200).',
  'Создание кейса из текста (для медиа): возьми за образец app/routers/manual.py create_post (analyze() -> Case + ner.create_relationships + alerting.evaluate + ActivityEvent + пересчёт avg_risk). Можно импортировать общие куски, но НЕ редактировать manual.py.',
]

const FRONTEND = [
  ...BASE,
  'FRONTEND (Next.js 15, TS, Tailwind, framer-motion, reactflow, recharts). Русский во всём.',
  'API: import { useApi, apiGet, apiPost, apiDelete, apiUpload, getToken, setToken, clearToken, reportUrl } from "@/lib/api". apiUpload(path, FormData) для файлов.',
  'Локализация значений: import { cat, sev, stat, verdict, etype, UI } from "@/lib/i18n" (cat/sev/stat/verdict/etype для отображения, в API уходят англ. значения).',
  'Компоненты: Card/CardHeader/CardTitle/CardContent, Badge/SeverityBadge, Button, Input/Select, Skeleton/CardSkeleton/TableSkeleton, EmptyState/ErrorState (@/components/ui/*), RiskPill/StatPill (@/components/widgets), PageHeader (@/components/page-header), format (@/lib/format).',
  'Дизайн: тёмный enterprise (#0b1220/#111827/#1f2937, accent #38bdf8), стеклянные панели (border border-border bg-card/80 backdrop-blur-sm shadow-card), анимации framer-motion, скелетоны загрузки, пустые состояния.',
  'Держи TypeScript КОМПИЛИРУЕМЫМ. НЕ редактировать lib/api.ts, lib/i18n.ts, components/layout/*, app/main-layout. Редактировать только указанные страницы; новые страницы создавать как app/<route>/page.tsx.',
]

const COMPONENTS = [
  { key: 'be-media', phase: 'Backend', effort: 'high', kind: 'b', spec: [
    'Создай app/routers/media.py. POST /media/upload (multipart): UploadFile file + Form поля (platform, username?, account_id?, title?, caption?, views?, likes?). По content-type: image/* -> vision.analyze_image(bytes,mime); audio/* -> vision.transcribe_audio. Собери transcript = (vision.transcript_like или ocr_text или audio.text) + caption. Если vision/whisper в fallback и caption пуст -> всё равно создай кейс из caption/имени файла, пометив vision_mode=fallback.',
    'Создай Video + Case ровно как app/routers/manual.py create_post (та же логика: analyze(), ner.create_relationships, alerting.evaluate, ActivityEvent kind=ingest actor="upload", source "src_upload", пересчёт avg_risk). В detected_objects добавь объекты из vision (если есть). Верни {status, case_id, risk_score, category, severity, vision_mode, ocr_text, objects, summary}.',
    'Не хранить байты файла. Лениво использовать vision (он сам gated).',
  ].join('\n') },
  { key: 'be-analyst', phase: 'Backend', effort: 'high', kind: 'b', spec: [
    'Создай app/routers/analyst.py. POST /ai/analyst {message}: ОБЩЕплатформенный ИИ-аналитик (RAG по всей базе). Собери контекст: топ-кейсы по риску, статистику (кол-во кейсов/критических/сетей), и если в message есть значение сущности (кошелёк/@канал/домен/телефон) — найди связанные кейсы/аккаунты через Entity+CaseEntity. Сформируй РУССКИЙ системный промпт «старший аналитик финансовой разведки, отвечай только по данным, добавляй ссылки на кейсы». openai_llm.chat -> reply. citations=[{label,ref}] на найденные кейсы/сущности. mode real|fallback.',
    'Fallback (без ключа): детерминированный русский ответ — если в сообщении есть значение сущности, перечисли связанные кейсы и аккаунты; иначе верни сводку по платформе (кол-во кейсов, критических, топ-категории, топ-сети). Всегда HTTP 200.',
    'Также GET /ai/analyst/suggestions -> список русских примеров вопросов.',
  ].join('\n') },
  { key: 'be-ops', phase: 'Backend', effort: 'high', kind: 'b', spec: [
    'Создай app/models_ops.py (таблица entity_monitors(id pk, entity_id FK->entities.id, baseline_cases int, baseline_risk float, active bool default true, created_at, last_checked)) и app/routers/intel_ops.py.',
    'GET /networks/auto: автоматические кластеры. Построй граф (networkx) где узлы — кейсы, ребро если кейсы делят сущность (CaseEntity) или аккаунт; верни connected_components с >=2 кейсами как {id, size, cases:[], shared_entities:[], shared_accounts:[], risk_avg}. Лениво import networkx.',
    'IOC-экспорт: GET /export/iocs.csv и GET /export/iocs.json — все сущности (type,value,risk,linked_cases,first_seen,last_seen). GET /export/iocs.stix — упрощённый STIX 2.1 bundle (indicators с pattern по типу: wallet->[financial-account], domain->[domain-name:value], email, phone, telegram->user-account). StreamingResponse.',
    'Импорт: POST /watchlists/import (multipart CSV: term,type,severity или просто строки) -> создаёт Watchlist (реюзай app.models.Watchlist), вернёт {created}.',
    'Мониторы: POST /monitors {entity_id} -> создаёт entity_monitor с baseline=текущее число связанных кейсов и риск. GET /monitors -> список с delta_cases (текущее - baseline) и текущим риском; помечает changed=true если выросло. DELETE /monitors/{id}.',
  ].join('\n') },

  { key: 'fe-media', phase: 'Frontend', effort: 'medium', kind: 'f', spec: [
    'Отредактируй app/manual/page.tsx: добавь ТРЕТЬЮ вкладку «Загрузить медиа» (рядом с «Добавить пост»/«Добавить аккаунт»). В ней: dropzone/выбор файла (image/* или audio/*), превью имени файла (и картинки для image), необязательная подпись (caption), платформа, ник автора. По кнопке «Проанализировать файл» -> apiUpload("/media/upload", FormData с file и полями) -> покажи результат в том же стиле, что и у вкладки поста (риск, категория, severity, vision_mode чип «OpenAI Vision», распознанный текст/объекты, кнопка «Открыть кейс»). Не ломай существующие вкладки. Сохрани компиляцию.',
  ].join('\n') },
  { key: 'fe-live', phase: 'Frontend', effort: 'medium', kind: 'f', spec: [
    'Создай components/live-ticker.tsx — клиентский компонент: открывает EventSource("/backend/api/stream"), складывает входящие события (data JSON: {kind,actor,message,case_id,created_at}) в список (макс 12), показывает «бегущую» ленту-плашку с пульсирующим индикатором «В реальном времени» и анимацией появления (framer-motion). Клик по событию с case_id -> переход на /cases/{id} (next/link). При ошибке/закрытии EventSource тихо переподключается.',
    'Отредактируй app/page.tsx (Командный центр): смонтируй <LiveTicker/> вверху страницы (под заголовком) как живую ленту угроз. Не ломай существующие KPI/графики/виджеты.',
  ].join('\n') },
  { key: 'fe-analyst', phase: 'Frontend', effort: 'medium', kind: 'f', spec: [
    'Отредактируй app/copilot/page.tsx («ИИ-следователь»): добавь переключатель режима «Весь массив данных» / «Конкретный кейс». В режиме «Весь массив» вызывай POST /ai/analyst {message} (без case_id) и показывай ответ + цитаты (кликабельные чипы на /cases/{id}); стартовые вопросы бери из GET /ai/analyst/suggestions (если есть) или захардкодь русские примеры («Покажи все кейсы с этим кошельком», «Сводка угроз за неделю», «Кто оператор крупнейшей сети»). Существующий режим кейса (если есть case_id в query) оставь. Сохрани компиляцию.',
  ].join('\n') },
  { key: 'fe-ops', phase: 'Frontend', effort: 'medium', kind: 'f', spec: [
    'Создай app/ops/page.tsx («Операции и обмен данными»): три блока — (1) «Экспорт IOC»: кнопки скачивания CSV/JSON/STIX (ссылки на /backend/api/export/iocs.csv|.json|.stix); (2) «Импорт списка наблюдения»: загрузка CSV через apiUpload("/watchlists/import", form) + результат; (3) «Мониторинг сущностей»: GET /monitors таблицей (значение, тип, базовые кейсы, текущая дельта, риск, индикатор changed), кнопка удаления (DELETE /monitors/{id}). Также покажи блок «Авто-связанные сети» из GET /networks/auto (кластеры: размер, средний риск, общие сущности).',
    'Отредактируй app/entities/[id]/page.tsx: добавь кнопку «Следить за сущностью» -> POST /monitors {entity_id} (после успеха показать «Отслеживается»). Не ломай существующий граф/карточки.',
  ].join('\n') },
  { key: 'fe-board', phase: 'Frontend', effort: 'medium', kind: 'f', spec: [
    'Создай app/board/page.tsx («Доска расследований», kanban). Колонки по статусу: open(Открыт)/in_review(На проверке)/escalated(Эскалирован)/closed(Закрыт) (подписи через stat()). Для каждой колонки грузи GET /cases?status=<value>&page_size=50 (значения статусов в API — английские). Карточка кейса: id, заголовок, RiskPill, категория (cat()), severity. Кнопки перемещения статуса (стрелки) -> PATCH /cases/{id}/status?status=<next> (эндпоинт существует), затем refetch. Без внешних DnD-библиотек. Анимации framer-motion, скелетоны.',
  ].join('\n') },
  { key: 'fe-auth', phase: 'Frontend', effort: 'medium', kind: 'f', spec: [
    'Создай app/login/page.tsx («Вход»): форма email+пароль -> POST /auth/login -> setToken(access_token) -> router.push("/"). Ссылка «Создать первого администратора» -> POST /auth/seed-admin. Красивый центрированный тёмный экран входа с логотипом-щитом.',
    'Создай app/users/page.tsx («Пользователи и роли»): список (если /auth/me доступен покажи текущего), форма создания пользователя -> POST /auth/register {email,password,role(viewer/analyst/admin)}; список существующих если есть эндпоинт (иначе только создание + текущий пользователь из /auth/me). Подсказка, что авторизация включается флагом AUTH_ENABLED.',
    'Создай components/auth-menu.tsx — клиентский компонент: если getToken() есть, показывает «Выйти» (clearToken + reload) и пытается GET /auth/me; иначе ссылку «Вход» на /login. (Интегратор сам вставит его в шапку.)',
  ].join('\n') },
]

phase('Backend')
log('Advanced upgrade: ' + COMPONENTS.length + ' components (media+vision, live+analyst, ops, board+auth).')

const results = await parallel(
  COMPONENTS.map((c) => () =>
    agent(
      (c.kind === 'b' ? BACKEND : FRONTEND).join('\n') +
        '\n\n=== КОМПОНЕНТ: ' + c.key + ' ===\n' + c.spec +
        '\n\nСделай сейчас (реальный код, русский UI, additive, компилируется). Затем верни manifest.',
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
  nav: uniq(ok.flatMap((r) => (r.manifest && r.manifest.nav) || [])),
  files: ok.flatMap((r) => (r.manifest && r.manifest.files_written) || []),
  per_component: ok.map((r) => ({ key: r.key, notes: r.manifest && r.manifest.notes })),
}

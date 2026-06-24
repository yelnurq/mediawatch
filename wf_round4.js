export const meta = {
  name: 'amw-round4',
  description: 'LLM-classify+translate, daily digest+notifications, batch import+ZIP export, alert-rules+editable weights+audit',
  phases: [{ title: 'Backend' }, { title: 'Frontend' }],
}

const MANIFEST = {
  type: 'object', additionalProperties: false,
  required: ['component', 'files_written', 'router_modules', 'new_tables', 'beat_tasks', 'notes'],
  properties: {
    component: { type: 'string' },
    files_written: { type: 'array', items: { type: 'string' } },
    router_modules: { type: 'array', items: { type: 'string' } },
    new_tables: { type: 'array', items: { type: 'string' } },
    beat_tasks: { type: 'array', items: { type: 'string' }, description: 'celery task dotted-paths to schedule' },
    notes: { type: 'string' },
  },
}

const BASE = [
  'Проект AI Media Watch, /var/www/ai-media-watch. РАБОТАЮЩАЯ система, additive-only, не ломать. Весь UI на русском. docker compose up --build должен оставаться зелёным. Тяжёлые/сетевые зависимости — лениво, try/except, graceful fallback.',
  'OpenAI сейчас рабочий (ключ валиден). Провайдеры: from app.providers import openai_llm (chat/classify/translate_ru/embed/available/mode), vision. Все с fallback.',
]
const BACKEND = [...BASE,
  'BACKEND FastAPI/py3.12. БД: from app.database import get_db, SessionLocal, Base. Модели в app/models*.py. Новые роутеры: app/routers/NAME.py с router=APIRouter(); интегратор подключит под /api. Ошибки -> graceful JSON HTTP200. Русские тексты.',
  'Celery: from app.celery_app import celery; @celery.task(name="app.tasks_X.func"). НЕ редактировать celery_app.py (интегратор сам добавит beat-расписание из beat_tasks).',
]
const FRONTEND = [...BASE,
  'FRONTEND Next15/TS/Tailwind/framer-motion. API: import { useApi, apiGet, apiPost, apiDelete, apiUpload } from "@/lib/api". i18n: import { cat, sev, stat, verdict, etype } from "@/lib/i18n". Компоненты: Card*, Badge/SeverityBadge, Button, Input/Select, Skeleton, EmptyState/ErrorState (@/components/ui/*), RiskPill/StatPill (@/components/widgets), PageHeader (@/components/page-header). Тёмный enterprise, стеклянные панели, анимации, скелетоны. TypeScript ДОЛЖЕН компилироваться. НЕ трогать lib/*, components/layout/*. Новые страницы: app/<route>/page.tsx.',
]

const COMPONENTS = [
  { key: 'be-classify', phase: 'Backend', effort: 'medium', kind: 'b', spec: [
    'Создай app/routers/classify.py: POST /ai/classify {text} -> openai_llm.classify(text); при mode!=real fallback на app.risk_engine.detect_category (вернёт {category, mode:"fallback"}). POST /cases/{id}/translate -> берёт case.video.transcript, openai_llm.translate_ru; fallback {text:исходный, mode:"fallback"}; возвращает {text, mode, source_lang?}.',
    'Отредактируй app/routers/manual.py И app/routers/media.py: ПОСЛЕ result=analyze(...) и ДО создания Case, если openai_llm.available(): c=openai_llm.classify(transcript); если c["mode"]=="real": result.category=c["category"] (LLM-категория важнее лексики). Только это добавление, остальное не трогать.',
  ].join('\n') },
  { key: 'be-notify', phase: 'Backend', effort: 'high', kind: 'b', spec: [
    'Создай app/notify.py: send_telegram(text), send_email(subject,text), send_webhook(payload) — лениво, из app.config.settings (telegram_bot_token/telegram_chat_id через httpx Bot API; smtp_* через stdlib smtplib; alert_webhook_url через httpx). Каждая возвращает {ok, detail}, не падает. notify_all(subject,text,meta) шлёт во все настроенные каналы, возвращает список результатов.',
    'Создай app/models_digest.py: таблица digests(id pk, title, body text, period_start, period_end, stats JSON, created_at).',
    'Создай app/tasks_digest.py: @celery.task(name="app.tasks_digest.generate_digest") -> собирает за последние 24ч (новые кейсы, критические, новые сети/кампании, топ растущих категорий, новые алерты), генерит русское резюме через openai_llm.chat (fallback — детерминированный русский текст), сохраняет Digest, возвращает {id}. @celery.task(name="app.tasks_digest.scan_and_notify") -> находит непрочитанные критические alerts/кейсы с риском>=settings.notify_min_risk, по которым ещё не слали уведомление (помечай meta), и шлёт notify_all. ',
    'Создай app/routers/digests.py: GET /digests (список), GET /digests/{id}, POST /digests/run (вызывает generate_digest синхронно и возвращает дайджест), POST /notify/test (шлёт тестовое уведомление, возвращает результаты каналов), GET /notify/status (какие каналы настроены: telegram/email/webhook bool).',
    'beat_tasks: ["app.tasks_digest.generate_digest","app.tasks_digest.scan_and_notify"].',
  ].join('\n') },
  { key: 'be-batch-export', phase: 'Backend', effort: 'medium', kind: 'b', spec: [
    'Создай app/routers/batch.py: POST /manual/batch — принимает либо JSON {items:[{platform,username?,title?,transcript,views?,likes?}]}, либо multipart CSV-файл (колонки platform,username,title,transcript,views,likes). Для каждого элемента создаёт кейс ТОЙ ЖЕ логикой, что app/routers/manual.py create_post (импортируй и переиспользуй вспомогательные части или повтори: analyze -> Case + ner.create_relationships + alerting.evaluate + ActivityEvent). Возвращает {created:[case_id...], failed:int, total}. Ограничь до 200 элементов за вызов, логируй прогресс.',
    'Создай app/routers/export_bundle.py: GET /cases/{id}/bundle.zip — StreamingResponse application/zip с zipfile в памяти: report.pdf (переиспользуй логику генерации из app/routers/reports.py: можно import и вызвать его функцию построения, либо собрать заново), case.json (полные данные кейса: поля Case + видео + аккаунт + сущности + индикаторы), graph.json (из app.graph_builder.build_graph(case_id=...)), evidence.txt (таймлайн+OCR+транскрипт). Имя файла {case_id}-bundle.zip.',
  ].join('\n') },
  { key: 'be-rules', phase: 'Backend', effort: 'high', kind: 'b', spec: [
    'Создай app/models_rules.py: таблица alert_rules(id pk, name, category nullable, min_risk float default 0, indicator nullable, action str("alert"|"escalate"|"notify"), severity str, enabled bool default true, created_at, hits int default 0).',
    'Создай app/routers/rules.py: CRUD правил — GET /rules, POST /rules {name,category?,min_risk?,indicator?,action,severity?}, POST /rules/{id}/toggle, DELETE /rules/{id}. POST /rules/evaluate?case_id= — применяет активные правила к кейсу (если совпадает category и risk>=min_risk и (indicator пуст или есть среди case.indicators)) -> выполняет action: alert(создать Alert), escalate(case.analyst_verdict="escalated",status="escalated"), notify(app.notify.notify_all); возвращает сработавшие правила.',
    'Веса риск-движка: GET /system/risk-weights -> {weights: app.risk_engine.active_weights(), defaults: app.risk_engine.WEIGHTS}. POST /system/risk-weights {weights:{speech,ocr,visual,metadata,network}} -> app.risk_engine.set_runtime_weights(weights) + сохрани JSON в AppSetting "risk_weights" через app.settings_store.set_setting. Возвращает применённые веса.',
    'Аудит: GET /audit?limit=&kind= -> читает app.security.models AuditLog (таблица audit_logs: actor,action,resource,ip,detail,created_at); если таблицы/модуля нет — верни {items:[]}. Также включи события app.models.ActivityEvent kind in (review,case,system) как аудит, объединив и отсортировав по времени.',
  ].join('\n') },

  { key: 'fe-case-extras', phase: 'Frontend', effort: 'medium', kind: 'f', spec: [
    'Отредактируй app/cases/[id]/page.tsx (НЕ ломать существующее): (1) кнопка «Перевести на русский» рядом с транскриптом -> POST /cases/{id}/translate, показать перевод под оригиналом с чипом «OpenAI»; (2) кнопка «Экспорт ZIP» в шапке рядом с «Экспорт отчёта» -> ссылка на /backend/api/cases/{id}/bundle.zip (target=_blank). Сохрани компиляцию.',
  ].join('\n') },
  { key: 'fe-manual-batch', phase: 'Frontend', effort: 'medium', kind: 'f', spec: [
    'Отредактируй app/manual/page.tsx: добавь ЧЕТВЁРТУЮ вкладку «Массовый импорт». В ней: textarea для JSON ({items:[...]}) ИЛИ загрузка CSV-файла; кнопка «Импортировать» -> для JSON apiPost("/manual/batch", body); для CSV apiUpload("/manual/batch", form). Покажи результат: создано N кейсов, со списком ссылок на /cases/{id} (первые 20) и кол-во ошибок. Не ломай вкладки post/account/media.',
  ].join('\n') },
  { key: 'fe-digest', phase: 'Frontend', effort: 'medium', kind: 'f', spec: [
    'Создай app/digests/page.tsx («Дайджесты угроз»): кнопка «Сформировать сейчас» -> POST /digests/run, список дайджестов (GET /digests) с заголовком/датой/статистикой, раскрытие тела дайджеста. Блок «Каналы уведомлений» — GET /notify/status (telegram/email/webhook вкл/выкл) + кнопка «Отправить тест» -> POST /notify/test с результатом. Чип «OpenAI» если резюме от модели. Красивый enterprise-вид.',
  ].join('\n') },
  { key: 'fe-rules-audit', phase: 'Frontend', effort: 'high', kind: 'f', spec: [
    'Создай app/rules/page.tsx («Правила и риск-движок»): (1) список правил GET /rules + форма создания (имя, категория select, мин.риск, индикатор?, действие select alert/escalate/notify, severity) + toggle/delete; (2) блок «Веса риск-движка»: GET /system/risk-weights, 5 слайдеров (speech/ocr/visual/metadata/network) с подписями (Речь/OCR/Видео/Метаданные/Сеть), кнопка «Сохранить» -> POST /system/risk-weights {weights}. Покажи проценты.',
    'Создай app/audit/page.tsx («Журнал аудита»): таблица GET /audit (время, актор, действие, ресурс/кейс) с фильтром по kind и автообновлением. Скелетоны/пустые состояния.',
  ].join('\n') },
]

phase('Backend')
log('Round 4: ' + COMPONENTS.length + ' components (classify+translate, digest+notify, batch+zip, rules+weights+audit).')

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
  beat_tasks: uniq(ok.flatMap((r) => (r.manifest && r.manifest.beat_tasks) || [])),
  files: ok.flatMap((r) => (r.manifest && r.manifest.files_written) || []),
  per_component: ok.map((r) => ({ key: r.key, notes: r.manifest && r.manifest.notes })),
}

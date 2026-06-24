export const meta = {
  name: 'amw-round5',
  description: 'Domain features: duplicates/operators, license-check+complaints, active-learning+saliency+calibration, media markers UI',
  phases: [{ title: 'Backend' }, { title: 'Frontend' }],
}

const MANIFEST = {
  type: 'object', additionalProperties: false,
  required: ['component', 'files_written', 'router_modules', 'notes'],
  properties: {
    component: { type: 'string' },
    files_written: { type: 'array', items: { type: 'string' } },
    router_modules: { type: 'array', items: { type: 'string' } },
    notes: { type: 'string' },
  },
}

const BASE = [
  'Проект AI Media Watch, /var/www/ai-media-watch. РАБОТАЮЩАЯ система, additive-only, не ломать. Весь UI на русском. docker compose up --build зелёный. Тяжёлые/сетевые импорты — лениво, try/except, graceful.',
  'Тема: непрерывный анализ видео соцсетей на нелегальный гэмблинг/пирамиды/мошенничество; риск, объяснения, приоритизация.',
  'OpenAI рабочий: from app.providers import openai_llm (chat/classify/translate_ru/assess/embed/available). Русские промпты и ответы. При недоступности — детерминированный русский fallback.',
]
const BACKEND = [...BASE,
  'BACKEND FastAPI/py3.12. Только НОВЫЕ файлы (не редактировать main.py/config.py/models.py/pipeline.py/requirements.txt/docker-compose.yml/существующие роутеры/media.py). БД: from app.database import get_db, SessionLocal, Base. Роутер: app/routers/NAME.py с router=APIRouter(); интегратор подключит под /api. Ошибки -> graceful JSON HTTP200.',
  'Существующие модели (app.models): Case(id,video_id,risk_score,category,severity,indicators(JSON),detected_objects(JSON),analyst_verdict,source_id,created_at,...), Video(id,account_id,campaign_id,views,transcript), Account, Entity, Campaign, CaseEntity. Перцептивные хеши: from app.models_media import MediaHash (поля video_id, case_id, phash, kind). Хэмминг: from app.providers.phash import hamming.',
]
const FRONTEND = [...BASE,
  'FRONTEND Next15/TS/Tailwind/framer-motion/reactflow. API: import { useApi, apiGet, apiPost } from "@/lib/api". i18n: import { cat, sev } from "@/lib/i18n". Компоненты: Card*, Badge/SeverityBadge, Button, Input/Select, Skeleton, EmptyState/ErrorState (@/components/ui/*), RiskPill/StatPill (@/components/widgets), PageHeader (@/components/page-header), format (@/lib/format). Тёмный enterprise, стеклянные панели, анимации, скелетоны, пустые состояния. TypeScript ДОЛЖЕН компилироваться. НЕ трогать lib/*, components/layout/*.',
]

const COMPONENTS = [
  { key: 'be-duplicates', phase: 'Backend', effort: 'high', kind: 'b', spec: [
    'Создай app/routers/duplicates.py (router=APIRouter(tags=["duplicates"])).',
    'GET /cases/{case_id}/duplicates: взять phash этого кейса из MediaHash (по case_id/video_id). Сравнить с phash всех остальных MediaHash через app.providers.phash.hamming; вернуть кейсы с расстоянием<=10 (похожие перезаливы), c полями {case_id, video_id, account, distance, similarity_pct=round((64-d)/64*100)}; отсортировать по distance. Если у кейса нет phash -> {items:[], note:"Перцептивный хеш недоступен (нет изображения)"}.',
    'GET /operators: атрибуция операторов. Сгруппируй аккаунты/кампании по ОБЩИМ сущностям (кошельки/Telegram/домены через Entity+CaseEntity+Video.account_id) и по совпадающим phash (перезаливы). Верни {operators:[{id, accounts:[...], networks:[campaign names], shared_wallets:[...], shared_telegram:[...], reposts:int, cases:int, risk_avg}]} — кластеры, где >=2 аккаунта связаны общими реквизитами/перезаливами. Лениво networkx (уже есть) для связных компонент.',
  ].join('\n') },
  { key: 'be-compliance', phase: 'Backend', effort: 'high', kind: 'b', spec: [
    'Создай app/routers/compliance.py (router=APIRouter(tags=["compliance"])). Данные: загрузи app/data/regulators.json и app/data/licensed_operators.json (json.load, пути через os.path рядом с app/data).',
    'GET /cases/{case_id}/license-check: определи бренды кейса (из case.detected_objects, метки вида "Бренд: X", и из category). Если категория гэмблинг/инвест и бренд НЕ в licensed -> {licensed:false, verdict:"Вероятно нелицензионный — бренд отсутствует в реестре лицензированных операторов", brands:[...], high_risk_match:[...пересечение с high_risk_brands...]}. Юрисдикция: по стране аккаунта (Account.country) сопоставь регулятора из regulators.json (иначе DEFAULT). Верни {licensed, verdict, brands, jurisdiction:{country, regulator, url}}.',
    'POST /cases/{case_id}/complaint {target?: "platform"|"regulator"}: собери доказательства (категория, риск, сводка, сущности, бренды) и через openai_llm.chat сгенерируй НА РУССКОМ официальную жалобу: для platform — запрос на блокировку контента площадке (Instagram/TikTok), для regulator — обращение в профильный регулятор по юрисдикции. Без ключа -> детерминированный русский шаблон жалобы из тех же данных. Верни {target, jurisdiction, text, mode}.',
  ].join('\n') },
  { key: 'be-learning', phase: 'Backend', effort: 'high', kind: 'b', spec: [
    'Создай app/routers/learning.py (router=APIRouter(tags=["learning"])).',
    'GET /learning/queue?limit=: очередь активного обучения — кейсы, по которым модель НАИМЕНЕЕ уверена. Если доступна app.ml.risk_model: для непросмотренных (analyst_verdict=="unreviewed") кейсов посчитай вероятность p (если есть predict с proba) и uncertainty=1-2*abs(p-0.5); иначе uncertainty по близости risk_score к 50 (uncertainty=1-abs(risk-50)/50). Верни топ по uncertainty {items:[{case_id,title,risk_score,category,uncertainty,analyst_verdict}]}.',
    'GET /cases/{case_id}/explain: объяснимость на уровне фрагмента. Верни {channels:[{channel(RU),value,contribution_pct}], top_phrases:[{phrase,weight}] (совпавшие ключевые слова/индикаторы из case.indicators и risk_factors), objects:[...], summary_ru:"какие сигналы дали основной вклад"}. Используй case.risk_speech/ocr/visual/metadata/network и app.risk_engine.active_weights() для вклада каждого канала.',
    'GET /risk/calibration: качество модели по подтверждённым вердиктам. Возьми кейсы с analyst_verdict in (confirmed,escalated,dismissed); посчитай: confirmed_high (risk>=70 и verdict confirmed/escalated), dismissed_high (risk>=70 но dismissed = ложные срабатывания), confirmed_low; precision=confirmed_high/(confirmed_high+dismissed_high); accuracy; кол-ва; средний риск подтверждённых vs отклонённых; drift_note (если средний риск отклонённых высок -> предупреждение). Верни {precision, accuracy, reviewed, confirmed, dismissed, avg_risk_confirmed, avg_risk_dismissed, note}.',
  ].join('\n') },

  { key: 'fe-operators', phase: 'Frontend', effort: 'medium', kind: 'f', spec: [
    'Создай app/operators/page.tsx («Операторы и перезаливы»): блок «Атрибуция операторов» (GET /operators) — карточки операторов: число аккаунтов, сетей, перезаливов, общие кошельки/Telegram, средний риск, список аккаунтов (ссылки на /accounts/{id}). Краткое пояснение, что оператор объединён по общим реквизитам/перезаливам. Скелетоны, пустое состояние. Enterprise-вид.',
  ].join('\n') },
  { key: 'fe-learning', phase: 'Frontend', effort: 'medium', kind: 'f', spec: [
    'Создай app/learning/page.tsx («Обучение и калибровка»): (1) «Очередь активного обучения» — GET /learning/queue: кейсы с низкой уверенностью модели (показать uncertainty как полосу), ссылки на /cases/{id}, кнопка «Обучить модель» -> POST /risk/train с показом метрик. (2) «Калибровка модели» — GET /risk/calibration: precision/accuracy, кол-во подтверждённых/отклонённых, средний риск, предупреждение о дрейфе. Карточки/полосы, скелетоны.',
  ].join('\n') },
  { key: 'fe-case-extras', phase: 'Frontend', effort: 'high', kind: 'f', spec: [
    'Отредактируй app/cases/[id]/page.tsx (НЕ ломать существующее, добавить новые карточки в правую/нижнюю часть). ВСЕ секции рендерить только если есть данные:',
    '(1) «Объяснение риска» — GET /cases/{id}/explain: вклад каналов (полосы с contribution_pct и RU-названиями), топ-фразы с весами, краткое summary_ru. Чип «объяснимость».',
    '(2) «Перезаливы / дубликаты» — GET /cases/{id}/duplicates: если items.length>0 — список похожих кейсов (ссылка /cases/{id}, аккаунт, similarity_pct); если note — показать пометку; если пусто и нет note — секцию скрыть.',
    '(3) «Лицензия и юрисдикция» — GET /cases/{id}/license-check: бейдж licensed/нелицензионный, вердикт, юрисдикция+регулятор; + две кнопки «Жалоба площадке» и «Жалоба регулятору» -> POST /cases/{id}/complaint {target} -> показать сгенерированный текст в раскрывающейся панели с кнопкой копирования. Чип «OpenAI» если mode real.',
    'Используй существующие useApi/apiPost/apiGet, Card/Button/Badge, sev()/cat(). Держи TypeScript компилируемым.',
  ].join('\n') },
  { key: 'fe-media-markers', phase: 'Frontend', effort: 'medium', kind: 'f', spec: [
    'Отредактируй app/manual/page.tsx — в блоке результата вкладки «Загрузить медиа» (MediaForm, переменная результата res) добавь отображение НОВЫХ полей ответа /media/upload: res.brands (бренды казино/букмекеров — чипы), res.qr_links (ссылки из QR — кликабельные/моноширинные), res.is_fake_payout (если true — красный бейдж «Поддельный скриншот выплаты»). Показывать блоки только если данные есть. Не ломать существующее отображение (риск/категория/объекты/сводка/кнопка кейса). TypeScript компилируется.',
  ].join('\n') },
]

phase('Backend')
log('Round 5: ' + COMPONENTS.length + ' components (duplicates/operators, compliance, learning, + UI).')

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
return {
  components: ok.map((r) => r.key),
  router_modules: [...new Set(ok.flatMap((r) => (r.manifest && r.manifest.router_modules) || []))],
  files: ok.flatMap((r) => (r.manifest && r.manifest.files_written) || []),
  per_component: ok.map((r) => ({ key: r.key, notes: r.manifest && r.manifest.notes })),
}

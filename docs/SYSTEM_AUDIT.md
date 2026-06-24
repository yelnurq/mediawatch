# AI Media Watch — Полный аудит системы

_Многоагентный аудит: 14 доменов + 9 сводных матриц. Привязка к коду, пометки [ФАКТ]/[ПРЕДПОЛОЖЕНИЕ]._

## Оглавление

1. Сбор данных и коллекторы
2. Ручной ввод, пакет и медиа (Vision)
3. Кейсы, расследования, рабочий процесс, отчёты
4. AI/LLM-аналитика и семантический поиск
5. Сущности, обогащение, сети, граф, IOC
6. Риск-движок и ML-детекция
7. Гео-разведка
8. Списки наблюдения, алерты, мониторы
9. Дайджесты и уведомления
10. Правила, веса риска, аудит
11. Обучение, калибровка, комплаенс
12. Командный центр, аналитика, SSE
13. Администрирование, система, наблюдаемость
14. Аутентификация, роли, GDPR, безопасность
15. Сводные матрицы и карты

---

## Домен: Сбор данных и коллекторы

Платформа AI Media Watch имеет два независимых контура сбора данных:
1. **Реальные коллекторы соцсетей** (`collectors.py` + модули `youtube/telegram/instagram/tiktok`) — capability-gated: работают «по-настоящему» только при наличии ключей/модулей, иначе детерминированно отдают `{"status":"disabled"}`. [ФАКТ] `backend/app/routers/collectors.py:25-64`
2. **Симулирующий движок непрерывного сбора** (`ingestion.collect`) — используется ручной кнопкой `/ingest/run` и Celery-beat автосбором; генерирует синтетические кейсы из пула сущностей. [ФАКТ] `backend/app/ingestion.py:41-174`

Общая инфраструктура: `persist_raw` и `create_video_case` в `collectors/__init__.py` — единственная точка связи коллектора с пайплайном анализа. [ФАКТ] `backend/app/collectors/__init__.py:35-46, 119-327`

Все эндпоинты домена смонтированы с префиксом `/api`. Роутер `collectors` подключён через список `_PRODUCTION_ROUTERS` (defensive import), `ingest` — в основном цикле. Ни один эндпоинт домена **не объявляет** `Depends(require_role(...))` или `get_current_user` — авторизация на уровне роутеров отсутствует. [ФАКТ] `backend/app/main.py:222-253`, `backend/app/routers/collectors.py`, `backend/app/routers/ingest.py`

---

## 1. POST /collectors/youtube/run — Запуск YouTube-коллектора

### Общая информация
- **Название:** Ручной запуск YouTube-коллектора.
- **Назначение:** Собрать свежие видео YouTube по поисковому запросу и/или каналу, прогнать каждое через пайплайн анализа и создать кейс. [ФАКТ] `collectors.py:70-76`, `youtube.py:74-209`
- **Для кого (роль):** Аналитик/админ (в dev-режиме `AUTH_ENABLED=false` — синтетический admin; роль на эндпоинте не проверяется). [ФАКТ] `backend/app/security/auth.py:33-40`, отсутствие Depends в `collectors.py`
- **Где расположен:** Endpoint `POST /api/collectors/youtube/run` в `backend/app/routers/collectors.py:70`. Реализация — `backend/app/collectors/youtube.py`. На фронте отдельной кнопки нет (страница `collection/page.tsx` вызывает только `/ingest/run`). [ПРЕДПОЛОЖЕНИЕ] вызывается из админ/служебных инструментов или напрямую через API.

### Бизнес-логика
- Решает задачу первичного забора реального контента из YouTube для крим-разведки.
- Используется при наличии `YOUTUBE_API_KEY` + пакета `googleapiclient`. [ФАКТ] `youtube.py:29-33, 80-93`
- Поддерживает процесс «discover → analyze → case»: каждое видео превращается в `Video` + `Case` через `create_video_case`. [ФАКТ] `youtube.py:185`

### Пошаговый сценарий
- **Шаг 1.** Клиент шлёт `POST /api/collectors/youtube/run?query=...&channel=...&max_results=10`. Backend валидирует query-параметры (Pydantic в сигнатуре: `max_results` 1..50). [ФАКТ] `collectors.py:71-74`
- **Шаг 2.** `_invoke("youtube", ...)` резолвит модуль (`_resolve`), вызывает `run(query, channel, max_results)`. [ФАКТ] `collectors.py:48-64, 76`
- **Шаг 3.** `run()` проверяет capability: модуль `googleapiclient` + ключ. При отсутствии — `record(disabled)` и возврат `{"status":"disabled","reason":...}`. [ФАКТ] `youtube.py:80-93`
- **Шаг 4.** Резолв канала (`_resolve_channel`: UC-id / `@handle` через `forHandle` / поиск по имени). [ФАКТ] `youtube.py:104-105, 219-245`
- **Шаг 5.** Поиск видео (`search.list`, `order=date`). При отсутствии query и channel — ранний выход `collected:0`. [ФАКТ] `youtube.py:107-138`
- **Шаг 6.** Сырой ответ поиска сохраняется в `raw_payloads` через `persist_raw`. [ФАКТ] `youtube.py:129`
- **Шаг 7.** `videos.list(part=snippet,statistics,contentDetails)` по найденным id; на каждое видео — `persist_raw(kind=video)` + best-effort транскрипт (`youtube_transcript_api`). [ФАКТ] `youtube.py:141-163`
- **Шаг 8.** Нормализация и `create_video_case(db, normalized)` — создаётся `Video` + `Case` + `CollectedVideo` + `ActivityEvent`. [ФАКТ] `youtube.py:165-186`, `__init__.py:119-327`
- **Шаг 9.** Инкремент `source.collected`, `source.flagged` (если risk≥70), `source.last_run`, итоговый `ActivityEvent(kind=ingest)`, `db.commit()`. [ФАКТ] `youtube.py:188-203`

### Техническая реализация
- **API:** `POST /api/collectors/youtube/run`; query-параметры `query:str=""`, `channel:str=""`, `max_results:int(1..50)=10`. [ФАКТ] `collectors.py:70-76`
- **Тело запроса:** нет (всё в query). [ФАКТ]
- **Структура ответа (real):** `{"status":"ok","mode":"real","collected":N,"items":[{"external_id","video_id","case_id","risk_score"}],"platform":"youtube"}`. [ФАКТ] `youtube.py:204-209`, `collectors.py:55`
- **Валидации:** `max_results` ge=1/le=50 (FastAPI Query); повторный клэмп `max(1,min(...,50))`. [ФАКТ] `collectors.py:74`, `youtube.py:95`
- **Бизнес-правила:** generic-title guard в `create_video_case` (логин-стена → кейс не создаётся, `skipped:true`). [ФАКТ] `__init__.py:142-151`
- **Таблицы/модели:** `RawPayload`, `Video`, `Case`, `CollectedVideo`, `Account`, `Entity`, `CaseEntity`, `Source`, `ActivityEvent`. [ФАКТ] `models_collect.py`, `__init__.py`
- **Очереди:** нет — синхронный вызов в HTTP-потоке. [ФАКТ]
- **События:** `ActivityEvent(kind="ingest")` дважды — на кейс и сводный. [ФАКТ] `__init__.py:315-325`, `youtube.py:193-202`
- **Интеграции:** YouTube Data API v3, youtube-transcript-api; OpenAI (контекстный re-assess в `create_video_case` при `openai_llm.available()`); провайдер-реестр `capabilities.record`. [ФАКТ] `youtube.py:100,67`, `__init__.py:198-228`, `openai_llm.py:28-29`

### Sequence Diagram
```
Аналитик -> API-клиент -> POST /api/collectors/youtube/run
  -> collectors.run_youtube -> _invoke("youtube") -> youtube.run()
    -> capabilities.has_module/env (gate)
    -> googleapiclient: search.list / videos.list
    -> youtube_transcript_api (best-effort)
    -> persist_raw -> RawPayload (БД)
    -> create_video_case -> pipeline.analyze (+OpenAI assess)
       -> Video/Case/CollectedVideo/Entity/CaseEntity/ActivityEvent (БД)
    -> db.commit
  <- {"status":"ok","collected":N,"items":[...]}
```

### Состояния
- **Начальное:** capability неизвестна; БД без новых строк.
- **Промежуточные:** `record(real)`; raw сохранён (flush); video/case созданы (flush).
- **Конечное:** `commit` (кейсы видны) ИЛИ `rollback` (ошибка, `status=error`) ИЛИ `disabled`/`ok collected:0`.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| `{"status":"disabled","reason":"google-api-python-client not installed"}` | нет пакета | HTTP 200, disabled | установить `google-api-python-client` |
| `{"status":"disabled","reason":"YOUTUBE_API_KEY not set"}` | нет ключа | HTTP 200, disabled | задать `YOUTUBE_API_KEY` |
| `{"status":"error","reason":...,"collected":0}` | ошибка API/квота/сеть на search/videos.list | HTTP 200, `record(fallback)`, без commit части | проверить квоту/ключ |
| `{"status":"ok","collected":0}` | нет query и channel, либо нет результатов | HTTP 200 | задать корректные параметры |
| 422 Unprocessable Entity | `max_results` вне 1..50 | FastAPI отклоняет | исправить параметр |
| `{"status":"error"}` (общий) | необработанный сбой → `db.rollback()` | HTTP 200, никогда не 500 | смотреть логи `amw.collectors.youtube` |

### Права доступа
- На эндпоинте проверки роли нет. В dev (`AUTH_ENABLED=false`) — синтетический admin. При `AUTH_ENABLED=true` доступ ограничивается только глобальным auth-middleware (если включён), но конкретной роли эндпоинт не требует. [ФАКТ] `auth.py:33-40, 279`, отсутствие Depends в роутере. [ПРЕДПОЛОЖЕНИЕ] это потенциальный пробел контроля доступа.

### Edge Cases
- **Пустые данные:** нет query/channel → `collected:0`. [ФАКТ] `youtube.py:118-120`
- **Некорректный канал:** `_resolve_channel` вернёт `""` → поиск без channelId. [ФАКТ] `youtube.py:219-245`
- **Логин-стена / только meta:** guard в `create_video_case` → `skipped`. [ФАКТ] `__init__.py:142-151`
- **Потеря соединения:** API-исключение → `status=error`, без 500. [ФАКТ] `youtube.py:124-127`
- **Дубликаты:** генерация `vid_id`/`case_id` с `while db.get(...)` — коллизии id исключены; но дублирование одного и того же видео при повторном запуске **не дедуплицируется** (нет проверки `RawPayload.external_id`). [ФАКТ] `__init__.py:160-163, 238-240`; [ПРЕДПОЛОЖЕНИЕ] повторный run создаст дубль кейса.
- **Конкурентность:** каждый run — своя `SessionLocal`; счётчик `cidx=db.query(Case).count()` под нагрузкой может дать коллизию id, но цикл `while` её устраняет. [ФАКТ] `__init__.py:236-240`
- **Деградация без ключа:** capability-gating → `disabled`. [ФАКТ]

### Пример
`POST /api/collectors/youtube/run?query=инвестиции быстрый доход&max_results=5` (ключ задан) → search вернул 5 видео → по каждому видео `videos.list` + транскрипт → `create_video_case` создал `vid_017`/`CASE-2026-0042` (risk 78, OpenAI подтвердил «инвестиционное мошенничество») → `source.collected += 5`, `flagged += 1` → ответ `{"status":"ok","mode":"real","collected":5,"items":[{"external_id":"abc","video_id":"vid_017","case_id":"CASE-2026-0042","risk_score":78}, ...]}`.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | POST с query/max_results | валидация Query | запрос принят |
| 2 | — | capability-gate | real или disabled |
| 3 | — | search+videos.list, persist_raw | RawPayload строки |
| 4 | — | create_video_case×N | Video/Case/CollectedVideo |
| 5 | — | commit, ActivityEvent | кейсы и активность |

---

## 2. POST /collectors/telegram/run — Запуск Telegram-коллектора

### Общая информация
- **Название:** Сбор разведданных из Telegram-канала.
- **Назначение:** Получить метаданные канала, последние сообщения (медиа-метаданные, форварды, реакции, упоминания/url/хэштеги), нормализовать сущности и сохранить их. [ФАКТ] `telegram.py:1-19, 201-371, 422-494`
- **Для кого:** Аналитик/админ; роль не проверяется.
- **Где:** `POST /api/collectors/telegram/run` (`collectors.py:79-85`); реализация `backend/app/collectors/telegram.py`.

### Бизнес-логика
- Решает задачу глубокого OSINT по Telegram (граф форвардов/упоминаний). Активна при Telethon + `TELEGRAM_API_ID`/`TELEGRAM_API_HASH` + авторизованная `TELEGRAM_SESSION`. [ФАКТ] `telegram.py:38-44, 231-239`
- В отличие от YouTube/IG/TikTok **не создаёт Video/Case** — только `RawPayload` + нормализованные `Entity`. [ФАКТ] `telegram.py:58-128`

### Пошаговый сценарий
- **Шаг 1.** `POST` с JSON body `{"channel":..,"limit":20}`. `run_telegram` извлекает `channel`, `limit`. [ФАКТ] `collectors.py:79-85`
- **Шаг 2.** `_invoke("telegram", channel, limit)` → `run()`. [ФАКТ]
- **Шаг 3.** `mode()`: если не `real` — `record(disabled)`, возврат причины. Пустой channel → `status=error "channel is required"`. [ФАКТ] `telegram.py:432-444`
- **Шаг 4.** `limit` клэмпится 1..1000. [ФАКТ] `telegram.py:446-450`
- **Шаг 5.** `_run_async(_collect_async)` — Telethon connect, `is_user_authorized` (иначе `disabled`), `get_entity`, сбор channel_info + сообщений с медиа/форвардами/реакциями/sender. [ФАКТ] `telegram.py:201-371`
- **Шаг 6.** Если loop уже запущен — выполнение в отдельном потоке с собственным loop. [ФАКТ] `telegram.py:379-416`
- **Шаг 7.** `_normalize_entities` → `_persist`: `persist_raw(kind=channel)` + upsert `Entity` в одной транзакции с `commit`. [ФАКТ] `telegram.py:134-167, 58-128, 482-483`

### Техническая реализация
- **API:** `POST /api/collectors/telegram/run`; body `dict` (`channel`, `limit` default 20). [ФАКТ] `collectors.py:80-85`
- **Ответ (ok):** `{"status":"ok","provider":"collector.telegram","channel":{...},"message_count":N,"messages":[...],"entities_extracted":E,"entities_persisted":P,"raw_id":id,"platform":"telegram"}`. [ФАКТ] `telegram.py:485-494`
- **Валидации:** body — нетипизированный dict (без Pydantic-модели); `limit` приводится к int, клэмп 1..1000; `TELEGRAM_API_ID` должен быть int. [ФАКТ] `telegram.py:446-450, 217-224`
- **Таблицы:** `RawPayload`, `Entity`. (НЕ создаёт Video/Case/CollectedVideo.) [ФАКТ] `telegram.py:72-114`
- **Очереди:** нет.
- **События:** `ActivityEvent` НЕ пишется этим коллектором. [ФАКТ] (отсутствует в `telegram.py`)
- **Интеграции:** Telethon (MTProto); capabilities.record.

### Sequence Diagram
```
Аналитик -> POST /api/collectors/telegram/run {channel,limit}
  -> run_telegram -> _invoke -> telegram.run() -> mode() gate
    -> _run_async(_collect_async) -> Telethon connect/auth/get_entity/iter_messages
    -> _normalize_entities
    -> _persist -> persist_raw(RawPayload) + Entity upsert + commit
  <- {"status":"ok","channel":..,"message_count":N,"entities_persisted":P}
```

### Состояния
- **Начальное:** capability/сессия неизвестны.
- **Промежуточные:** connect, authorized-check, сбор сообщений.
- **Конечное:** `ok` (raw+entities сохранены) / `disabled` (нет дел/сессии) / `error`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| `disabled "telethon not installed"` | нет Telethon | HTTP200 disabled | установить telethon |
| `disabled "TELEGRAM_API_ID/HASH not configured"` | нет кредов | HTTP200 disabled | задать env |
| `disabled "session not authorized"` | нет авторизованной сессии | HTTP200 disabled | задать валидный `TELEGRAM_SESSION` |
| `disabled "TELEGRAM_API_ID must be an integer"` | нечисловой id | HTTP200 disabled | исправить env |
| `error "channel is required"` | пустой channel | HTTP200 error | передать channel |
| `error <exc>` | сбой Telethon/сети | HTTP200 error, лог | смотреть логи |

### Права доступа
- Роль не проверяется; в dev — синтетический admin. [ФАКТ]

### Edge Cases
- **Пустой channel:** `error`. [ФАКТ] `telegram.py:438-444`
- **БД недоступна:** `_persist` ловит всё, возвращает `entities_persisted:0`, не падает. [ФАКТ] `telegram.py:115-128`
- **Loop уже запущен (async-воркер):** отдельный поток. [ФАКТ] `telegram.py:391-416`
- **Дубликаты entity:** upsert по `(type,value)` и по детерминированному id. [ФАКТ] `telegram.py:98-112`
- **Деградация:** `disabled` без падения.

### Пример
`POST /api/collectors/telegram/run {"channel":"@investfast_kz","limit":30}` (Telethon+session) → собрано 30 сообщений, channel_info `{scam:false, participants_count:12000}`, извлечено 14 entity (каналы/url/хэштеги), 9 новых persisted → `{"status":"ok","message_count":30,"entities_extracted":14,"entities_persisted":9,"raw_id":501}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | POST {channel,limit} | gate mode() | real/disabled |
| 2 | — | Telethon сбор | channel+messages |
| 3 | — | normalize+persist | RawPayload+Entity |
| 4 | — | commit | сущности в графе |

---

## 3. POST /collectors/instagram/run — Запуск Instagram-коллектора

### Общая информация
- **Название:** Сбор Instagram-медиа.
- **Назначение:** Собрать посты по `@handle` или `#hashtag`, создать Video+Case. Два пути: Meta Graph API (real) и Playwright-скрейпинг (fallback). [ФАКТ] `instagram.py:1-18, 44-50, 495-515`
- **Для кого:** Аналитик/админ; роль не проверяется.
- **Где:** `POST /api/collectors/instagram/run` (`collectors.py:88-94`); `backend/app/collectors/instagram.py`.

### Бизнес-логика
- **real:** `IG_ACCESS_TOKEN`+`IG_BUSINESS_ID`+httpx → Hashtag Search/Recent Media или Business Discovery. [ФАКТ] `instagram.py:46, 137-267`
- **fallback:** `ENABLE_PLAYWRIGHT`+playwright → public scrape (`_sharedData`/og-теги, поддержка cookies/proxy). [ФАКТ] `instagram.py:48, 273-489`
- Каждый пост → `create_video_case`. [ФАКТ] `instagram.py:176, 329`

### Пошаговый сценарий
- **Шаг 1.** `POST {"target"|"handle"|"username":..,"max_results":12}`. `run_instagram` извлекает target/max_results. [ФАКТ] `collectors.py:88-94`
- **Шаг 2.** `run()` клэмпит `max_results` 1..50, выбирает путь: Graph если креды есть, иначе Playwright, иначе `disabled`. [ФАКТ] `instagram.py:502-515`
- **Шаг 3 (Graph).** `_ensure_source`, httpx-клиент; `#` → hashtag-media, иначе business_discovery; по каждому item `persist_raw(kind=media)` + `_normalize_graph_item` + `create_video_case`; `source.collected++`. [ФАКТ] `instagram.py:155-199`
- **Шаг 3' (Playwright).** Сборка URL, `_playwright_scrape` (headless Chromium, cookies из `IG_COOKIES`, proxy из `PLAYWRIGHT_PROXY`), парсинг `_sharedData`/og-meta, `persist_raw(kind=media_scrape)`, `create_video_case`. [ФАКТ] `instagram.py:273-360, 362-489`
- **Шаг 4.** Итоговый `ActivityEvent(kind=ingest, mode=real|fallback)`, `commit`. [ФАКТ] `instagram.py:182-199, 335-352`

### Техническая реализация
- **API:** `POST /api/collectors/instagram/run`; body `dict` (`target`/`handle`/`username`, `max_results` default 12). [ФАКТ] `collectors.py:89-94`
- **Ответ:** `{"status":"ok","mode":"real"|"fallback","collected":N,"items":[...],"platform":"instagram"}`. [ФАКТ] `instagram.py:194-199, 347-352`
- **Валидации:** body нетипизированный dict; `max_results` клэмп 1..50. [ФАКТ] `instagram.py:502`
- **Бизнес-правила:** og-meta «Instagram photos and videos» отсекаются generic-guard'ом в `create_video_case` → `skipped`. [ФАКТ] `__init__.py:142-151`
- **Таблицы:** `RawPayload`, `Video`, `Case`, `CollectedVideo`, `Source`, `Account`, `Entity`, `CaseEntity`, `ActivityEvent`. [ФАКТ]
- **Интеграции:** Meta Graph API v19.0 (версия из `IG_GRAPH_VERSION`), Playwright, OpenAI assess, capabilities.record. [ФАКТ] `instagram.py:35-36, 91-96`, `__init__.py:198-228`

### Sequence Diagram
```
Аналитик -> POST /api/collectors/instagram/run {target,max_results}
  -> run_instagram -> _invoke -> instagram.run()
    -> [real] httpx Graph: ig_hashtag_search/recent_media | business_discovery
    -> [fallback] Playwright: chromium goto + _sharedData/og parse
    -> persist_raw -> create_video_case -> pipeline.analyze(+OpenAI)
    -> Video/Case/CollectedVideo + ActivityEvent + commit
  <- {"status":"ok","mode":..,"collected":N}
```

### Состояния
- **Начальное:** путь не выбран.
- **Промежуточные:** Graph-запросы / запуск браузера; persist_raw flush.
- **Конечное:** `ok`/`disabled`/`error`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| `disabled "IG_ACCESS_TOKEN/IG_BUSINESS_ID not set..."` | нет кредов и Playwright выкл | HTTP200 disabled | задать токены или `ENABLE_PLAYWRIGHT` |
| `disabled "httpx not installed"` | нет httpx | HTTP200 disabled | установить httpx |
| `disabled "playwright not installed"` | fallback без playwright | HTTP200 disabled | установить playwright+chromium |
| `error "browser launch failed..."` | нет браузера | HTTP200 error | установить chromium |
| `error <graph error>` | Graph 4xx/5xx/decode | HTTP200 error, rollback | проверить токен/лимиты |
| `ok collected:0` | пустой target / логин-стена | HTTP200 | задать target / cookies |

### Права доступа
- Роль не проверяется; dev — синтетический admin. [ФАКТ]

### Edge Cases
- **Логин-стена:** Graph-ошибка логируется, scrape отдаёт generic og → guard `skipped`. [ФАКТ] `instagram.py:217-219`, `__init__.py:142-151`
- **Авторизация cookies:** `IG_COOKIES` обходит часть стены. [ФАКТ] `instagram.py:389-391`, `__init__.py:104-116`
- **Дубликаты:** нет дедупа по external_id — повторный сбор создаст дубль кейса. [ПРЕДПОЛОЖЕНИЕ]
- **Деградация:** `real`→при сбое Graph ставит `record(fallback)` но возвращает error (не переключается на Playwright автоматически в `_run_graph`). [ФАКТ] `instagram.py:200-204`

### Пример
`POST {"target":"#easymoney","max_results":6}` (токены заданы) → `ig_hashtag_search` → id → `recent_media` 6 постов → 4 кейса создано, 2 `skipped` (короткая подпись) → `{"status":"ok","mode":"real","collected":6,"items":[...]}` (в items 2 элемента с `skipped:true`).

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | POST {target} | выбор пути | real/fallback/disabled |
| 2 | — | Graph/Playwright забор | items |
| 3 | — | persist_raw+create_video_case | Video/Case |
| 4 | — | commit+ActivityEvent | кейсы видны |

---

## 4. POST /collectors/tiktok/run — Запуск TikTok-коллектора

### Общая информация
- **Название:** Сбор TikTok-видео.
- **Назначение:** Собрать видео по ключевому слову или `@username`; Research API (real) либо Playwright (fallback); создать Video+Case. [ФАКТ] `tiktok.py:1-21, 52-63, 446-479`
- **Для кого:** Аналитик/админ; роль не проверяется.
- **Где:** `POST /api/collectors/tiktok/run` (`collectors.py:97-104`); `backend/app/collectors/tiktok.py`.

### Бизнес-логика
- **real:** `TIKTOK_CLIENT_KEY`+`TIKTOK_CLIENT_SECRET` → OAuth client-credentials → `research/video/query`. [ФАКТ] `tiktok.py:66-71, 123-223`
- **fallback:** Playwright скрейп `SIGI_STATE`/`__UNIVERSAL_DATA`. [ФАКТ] `tiktok.py:229-329`
- Эвристика разбора аргумента: `@`-handle или одиночный токен без пробелов/`#` = username, иначе keyword. [ФАКТ] `tiktok.py:453-460`

### Пошаговый сценарий
- **Шаг 1.** `POST {"query_or_user"|"query"|"username":..,"max_results":12}`. [ФАКТ] `collectors.py:97-104`
- **Шаг 2.** `run()` парсит username/query, клэмп `max_results` 1..100, открывает `SessionLocal`. [ФАКТ] `tiktok.py:453-465`
- **Шаг 3.** Если `_research_ready` → `_research_collect`: токен OAuth; при провале токена и доступном Playwright — fallback, иначе `error`. [ФАКТ] `tiktok.py:178-186`
- **Шаг 4.** Запрос `research/video/query` (окно дат ~текущий месяц), `persist_raw(kind=search)`, `_persist_items`. [ФАКТ] `tiktok.py:189-223`
- **Шаг 5.** Иначе `_playwright_collect`: goto, `_extract_from_page`/`_collect_item_modules`, `persist_raw(kind=scrape)`. [ФАКТ] `tiktok.py:229-310`
- **Шаг 6.** `_persist_items`: на каждый item `_normalize_research`/`_normalize_scraped` → `create_video_case`; пропуск без `external_id`; `source.collected++`; `ActivityEvent`; `commit`. [ФАКТ] `tiktok.py:382-440`

### Техническая реализация
- **API:** `POST /api/collectors/tiktok/run`; body dict (`query_or_user`/`query`/`username`, `max_results` default 12). [ФАКТ] `collectors.py:98-104`
- **Ответ:** `{"status":"ok","mode":"real"|"fallback","collected":N,"items":[...],"platform":"tiktok"}`. [ФАКТ] `tiktok.py:435-440`
- **Валидации:** body нетипизированный; `max_results` клэмп 1..100; в research `max_count` 1..100. [ФАКТ] `tiktok.py:462, 198`
- **Таблицы:** `RawPayload`, `Video`, `Case`, `CollectedVideo`, `Source`, `Account`, `Entity`, `CaseEntity`, `ActivityEvent`. [ФАКТ]
- **Интеграции:** TikTok Research API (open.tiktokapis.com), Playwright, OpenAI assess, capabilities.record. [ФАКТ] `tiktok.py:38-39`

### Sequence Diagram
```
Аналитик -> POST /api/collectors/tiktok/run {query_or_user,max_results}
  -> run_tiktok -> _invoke -> tiktok.run() -> разбор username/query
    -> [real] OAuth token -> research/video/query -> persist_raw
       (token fail -> playwright fallback или error)
    -> [fallback] Playwright SIGI_STATE parse -> persist_raw
    -> _persist_items: create_video_case×N -> Video/Case + ActivityEvent + commit
  <- {"status":"ok","mode":..,"collected":N}
```

### Состояния
- **Начальное:** путь/токен неизвестны.
- **Промежуточные:** OAuth, query/scrape, persist flush.
- **Конечное:** `ok`/`disabled`/`error`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| `disabled "TIKTOK_CLIENT_KEY/SECRET not set and ENABLE_PLAYWRIGHT not enabled"` | нет кредов и fallback | HTTP200 disabled | задать креды или Playwright |
| `error "research api authentication failed"` | OAuth неуспех, Playwright недоступен | HTTP200 error | проверить креды |
| `error <query error>` | сбой query, нет fallback | HTTP200 error | проверить квоту |
| `ok collected:0 "no query or username provided"` | пустой аргумент (Playwright) | HTTP200 | задать аргумент |
| `error <scrape error>` | сбой браузера | HTTP200 error | проверить chromium |

### Права доступа
- Роль не проверяется; dev — синтетический admin. [ФАКТ]

### Edge Cases
- **Эвристика аргумента:** `bitcoin scam` → keyword; `@user` или `user123` → username. [ФАКТ] `tiktok.py:453-460`
- **Авто-фолбэк:** только при провале OAuth/query и доступном Playwright. [ФАКТ] `tiktok.py:181-183, 216-217`
- **item без id:** пропускается. [ФАКТ] `tiktok.py:399-401`
- **Дубликаты:** нет дедупа по external_id. [ПРЕДПОЛОЖЕНИЕ]
- **Деградация:** общий `disabled`.

### Пример
`POST {"query_or_user":"@cryptoguru","max_results":4}` (Research API) → OAuth ok → query вернул 4 видео (с `voice_to_text`) → 4 кейса (transcript из voice_to_text) → `{"status":"ok","mode":"real","collected":4,"items":[...]}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | POST {query_or_user} | разбор+gate | real/fallback/disabled |
| 2 | — | OAuth/query или scrape | items |
| 3 | — | _persist_items | Video/Case |
| 4 | — | commit | кейсы видны |

---

## 5. POST /collectors/account/{account_id}/collect — Сбор по конкретному аккаунту

### Общая информация
- **Название:** Сбор контента конкретного аккаунта через коллектор его платформы.
- **Назначение:** Спарсить контент известного аккаунта (из таблицы `accounts`), маршрутизируя на нужный коллектор по `platform`. [ФАКТ] `collectors.py:107-132`
- **Для кого:** Аналитик/админ; роль не проверяется.
- **Где:** `POST /api/collectors/account/{account_id}/collect` (`collectors.py:107`).

### Бизнес-логика
- Решает задачу таргетированного добора по аккаунту в карточке аккаунта/расследования.
- Маршрутизация: youtube→channel, telegram→channel, instagram→target, tiktok/x/facebook→query_or_user. [ФАКТ] `collectors.py:122-132`

### Пошаговый сценарий
- **Шаг 1.** `POST /api/collectors/account/{id}/collect?max_results=10`. [ФАКТ] `collectors.py:107-109`
- **Шаг 2.** `db.get(Account, account_id)`; если нет — `{"status":"not_found"}`. [ФАКТ] `collectors.py:117-119`
- **Шаг 3.** Вычисляется `handle=username.lstrip('@')`, `plat=platform.lower()`. [ФАКТ] `collectors.py:120-121`
- **Шаг 4.** Диспетчеризация на `_invoke(...)`; для x/facebook вызывается `_invoke("x"/"facebook")` → `_resolve` вернёт `unknown platform` → `disabled`. [ФАКТ] `collectors.py:122-132, 36-37`
- **Шаг 5.** Прочие платформы → `disabled "коллектор не настроен"`. [ФАКТ] `collectors.py:131-132`

### Техническая реализация
- **API:** `POST /api/collectors/account/{account_id}/collect`; path `account_id:str`; query `max_results:int(1..50)=10`. [ФАКТ] `collectors.py:107-109`
- **Тело запроса:** нет.
- **Ответ:** делегируется коллектору (`ok`/`disabled`/`error`) либо `{"status":"not_found"}`. [ФАКТ] `collectors.py:119, 123-130`
- **Валидации:** `max_results` ge=1/le=50. [ФАКТ] `collectors.py:108`
- **Таблицы:** `Account` (чтение) + всё, что пишет соответствующий коллектор. [ФАКТ]
- **Замечание [ПРЕДПОЛОЖЕНИЕ]:** для `plat in ("x","facebook")` строка `"tiktok" if plat=="tiktok" else plat` передаёт `_invoke("x"/"facebook")`, который всегда `disabled` — это де-факто заглушка для несуществующих коллекторов.

### Sequence Diagram
```
Аналитик -> POST /api/collectors/account/{id}/collect?max_results
  -> collect_account -> db.get(Account)
     not found -> {"status":"not_found"}
     -> по platform: _invoke(youtube|telegram|instagram|tiktok|x|facebook)
       -> соответствующий collector.run()
  <- результат коллектора
```

### Состояния
- **Начальное:** аккаунт неизвестен.
- **Промежуточные:** найден аккаунт, выбран коллектор.
- **Конечное:** `not_found` / `ok` / `disabled` / `error`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| `{"status":"not_found","reason":"Аккаунт не найден"}` | нет аккаунта | HTTP200 | проверить id |
| `disabled "коллектор не настроен"` | платформа вне списка | HTTP200 disabled | — |
| `disabled` (x/facebook) | неизвестная платформа в `_resolve` | HTTP200 disabled | — |
| наследует ошибки коллектора | см. разделы 1-4 | HTTP200 | см. выше |
| 422 | `max_results` вне 1..50 | FastAPI | исправить |

### Права доступа
- Роль не проверяется; dev — синтетический admin. [ФАКТ]

### Edge Cases
- **Пустой username:** `handle=""` → коллектор отработает с пустым каналом (вероятно `collected:0`). [ФАКТ] `collectors.py:120`
- **Платформа в нестандартном регистре:** `lower()` нормализует. [ФАКТ] `collectors.py:121`
- **x/facebook:** всегда disabled. [ПРЕДПОЛОЖЕНИЕ]

### Пример
`POST /api/collectors/account/acc_youtube_investchannel/collect?max_results=5` → Account найден, platform=YouTube, handle=`investchannel` → `_invoke("youtube", channel="investchannel", max_results=5)` → результат YouTube-коллектора.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | POST account/{id}/collect | db.get(Account) | found/not_found |
| 2 | — | маршрут по platform | вызов коллектора |
| 3 | — | collector.run | ok/disabled/error |

---

## 6. GET /collectors/status — Статус коллекторов и счётчики

### Общая информация
- **Название:** Сводный статус коллекторов.
- **Назначение:** Показать доступность/режим каждого из 4 коллекторов и счётчики `raw_payloads`/`collected_videos`. [ФАКТ] `collectors.py:138-175`
- **Для кого:** Админ/аналитик (мониторинг).
- **Где:** `GET /api/collectors/status`.

### Бизнес-логика
- Диагностика capability-gating: какие коллекторы `real`/`fallback`/`disabled` и почему.

### Пошаговый сценарий
- **Шаг 1.** `GET /api/collectors/status`. [ФАКТ] `collectors.py:138`
- **Шаг 2.** По каждой платформе `_resolve` + вызов `mode()` модуля; формируется `{available, mode, reason}`. [ФАКТ] `collectors.py:141-164`
- **Шаг 3.** Подсчёт `RawPayload.count()` и `CollectedVideo.count()` (в try/except). [ФАКТ] `collectors.py:166-173`
- **Шаг 4.** Ответ `{"status":"ok","collectors":{...},"counts":{...}}`. [ФАКТ] `collectors.py:175`

### Техническая реализация
- **API:** `GET /api/collectors/status`; без параметров; `db: Session`. [ФАКТ] `collectors.py:138-139`
- **Ответ:** `{"status":"ok","collectors":{"youtube":{"available":bool,"mode":"real|fallback|disabled","reason":str},...},"counts":{"raw_payloads":int,"collected_videos":int}}`. [ФАКТ] `collectors.py:140-175`
- **Таблицы:** `RawPayload`, `CollectedVideo` (count). [ФАКТ]
- **Интеграции:** вызывает `mode()` каждого коллектора (которые читают env/модули). [ФАКТ]

### Sequence Diagram
```
Пользователь -> GET /api/collectors/status
  -> status() -> по платформам: _resolve + mod.mode()
  -> RawPayload.count()/CollectedVideo.count()
  <- {"status":"ok","collectors":{...},"counts":{...}}
```

### Состояния
- **Начальное/конечное:** read-only, без записи; всегда `ok`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| `mode:"disabled", reason` | нет ключа/модуля | информативно в ответе | задать env |
| counts=0 | таблицы недоступны/пусты | try/except → 0, debug-лог | проверить миграции |
| `mode:"unknown"` | у модуля нет `mode()` | строка unknown | — |

### Права доступа
- Роль не проверяется; dev — синтетический admin. [ФАКТ]

### Edge Cases
- **Модуль импортируется, но `mode()` бросает:** `mode="disabled"`, reason=exc. [ФАКТ] `collectors.py:161-163`
- **БД недоступна:** counts остаются 0. [ФАКТ] `collectors.py:172-173`

### Пример
Без ключей: `{"status":"ok","collectors":{"youtube":{"available":true,"mode":"disabled","reason":""},"telegram":{...disabled},"instagram":{...disabled},"tiktok":{...disabled}},"counts":{"raw_payloads":0,"collected_videos":0}}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | GET status | mode() по 4 платформам | статусы |
| 2 | — | count таблиц | counts |
| 3 | — | сборка ответа | JSON статус |

---

## 7. GET /collectors/raw/{id} — Просмотр сырого payload

### Общая информация
- **Название:** Инспекция вербатим-ответа провайдера.
- **Назначение:** Вернуть один `RawPayload` по числовому id для аудита/форензики. [ФАКТ] `collectors.py:178-195`
- **Для кого:** Аналитик/админ (форензика, доказательная база).
- **Где:** `GET /api/collectors/raw/{id}`.

### Бизнес-логика
- Обеспечивает прозрачность: исходные данные сохраняются неизменными (chain-of-custody). [ФАКТ] `models_collect.py:16-26`

### Пошаговый сценарий
- **Шаг 1.** `GET /api/collectors/raw/{id}` (id int). [ФАКТ] `collectors.py:178-179`
- **Шаг 2.** Импорт `RawPayload` (try/except → `disabled`). [ФАКТ] `collectors.py:180-183`
- **Шаг 3.** `db.get(RawPayload, id)`; нет → `not_found`. [ФАКТ] `collectors.py:184-186`
- **Шаг 4.** Возврат полей строки + сырой `payload`. [ФАКТ] `collectors.py:187-195`

### Техническая реализация
- **API:** `GET /api/collectors/raw/{id}`; path `id:int`. [ФАКТ] `collectors.py:178`
- **Ответ:** `{"status":"ok","id","platform","kind","external_id","fetched_at","payload"}`. [ФАКТ] `collectors.py:187-195`
- **Таблицы:** `RawPayload` (read). [ФАКТ]

### Sequence Diagram
```
Пользователь -> GET /api/collectors/raw/{id}
  -> get_raw -> db.get(RawPayload,id)
     none -> {"status":"not_found"}
  <- {"status":"ok","payload":{...}}
```

### Состояния
- read-only; `ok`/`not_found`/`disabled`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| `not_found` | нет строки | HTTP200 | проверить id |
| `disabled` | модель недоступна | HTTP200 | проверить миграции |
| 422 | id не int | FastAPI | исправить путь |

### Права доступа
- Роль не проверяется; dev — синтетический admin. [ФАКТ] [ПРЕДПОЛОЖЕНИЕ] сырые payload могут содержать PII — доступ стоит ограничить.

### Edge Cases
- **fetched_at = None:** возвращается `null`. [ФАКТ] `collectors.py:193`

### Пример
`GET /api/collectors/raw/501` → `{"status":"ok","id":501,"platform":"telegram","kind":"channel","external_id":"investfast_kz","fetched_at":"2026-06-18T10:00:00","payload":{"channel":{...},"messages":[...]}}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | GET raw/{id} | db.get | строка/none |
| 2 | — | сериализация | JSON payload |

---

## 8. GET /sources — Список источников + статус автосбора

### Общая информация
- **Название:** Список источников сбора.
- **Назначение:** Вернуть все `Source` (сортировка по `collected` убыв.) + настройки автосбора. Питает страницу `collection`. [ФАКТ] `ingest.py:15-32`, `collection/page.tsx:28`
- **Для кого:** Аналитик/админ.
- **Где:** `GET /api/sources`; UI `frontend/app/collection/page.tsx`.

### Бизнес-логика
- Витрина «коллекторов 24/7»: фронт фильтрует служебные `Manual`/`Upload`. [ФАКТ] `collection/page.tsx:61-63`

### Пошаговый сценарий
- **Шаг 1.** Фронт при монтировании и каждые 8 с дёргает `/sources` (+`/activity`). [ФАКТ] `collection/page.tsx:28-40`
- **Шаг 2.** Backend `db.query(Source).order_by(collected.desc())`. [ФАКТ] `ingest.py:17`
- **Шаг 3.** Сериализация items + блок `autocollect` из `settings`. [ФАКТ] `ingest.py:18-32`
- **Шаг 4.** Фронт считает `activeCount`, суммы `collected`/`flagged`, рисует карточки. [ФАКТ] `collection/page.tsx:61-160`

### Техническая реализация
- **API:** `GET /api/sources`; без параметров. [ФАКТ] `ingest.py:15-16`
- **Ответ:** `{"items":[{"id","platform","name","handle","status","collected","flagged","last_run","created_at"}],"autocollect":{"enabled","interval_seconds","video_cap"}}`. [ФАКТ] `ingest.py:18-32`
- **Таблицы:** `Source` (read); `settings` объект конфигурации (НЕ из БД — статичный `settings`, не `settings_store`). [ФАКТ] `ingest.py:27-31`, `config.py:31-33`

### Sequence Diagram
```
CollectionPage -> useApi("/sources")
  -> list_sources -> db.query(Source).order_by(collected desc)
  -> + settings.autocollect_*
  <- {"items":[...],"autocollect":{...}}
  -> рендер карточек коллекторов
```

### Состояния
- read-only; всегда `200` с items.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| `error` в UI (`ErrorState`) | сбой API | баннер ошибки | повтор/диагностика |
| `last_run.isoformat()` падает | last_run None | потенц. 500 | у Source default=func.now() → не None [ФАКТ] models.py:202 |

### Права доступа
- Роль не проверяется; dev — синтетический admin. [ФАКТ]

### Edge Cases
- **Нет источников:** items=[], фронт показывает 0/0. [ФАКТ]
- **autocollect показывает `settings`, не runtime-флаг из `settings_store`** — возможна рассинхронизация с фактическим поведением `collect()`, который читает `get_bool(db,...)`. [ФАКТ] `ingest.py:28` vs `ingestion.py:45`; [ПРЕДПОЛОЖЕНИЕ] это расхождение источника правды.

### Пример
`GET /api/sources` → `{"items":[{"id":"src_youtube_api","platform":"youtube","name":"YouTube Data API v3","status":"active","collected":42,"flagged":7,...}],"autocollect":{"enabled":true,"interval_seconds":120,"video_cap":220}}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | открыть /collection | GET /sources | список источников |
| 2 | — | + autocollect cfg | плитка «Автосбор» |
| 3 | каждые 8с | повтор | live-обновление |

---

## 9. POST /sources/{id}/toggle — Пауза/возобновление источника

### Общая информация
- **Название:** Переключение статуса источника.
- **Назначение:** Активировать/приостановить источник (active↔paused). [ФАКТ] `ingest.py:35-42`
- **Для кого:** Аналитик/админ.
- **Где:** `POST /api/sources/{source_id}/toggle`; UI — кнопка Pause/Play на карточке. [ФАКТ] `collection/page.tsx:54-57, 145-156`

### Бизнес-логика
- Управляет тем, какие источники участвуют в автосборе: `collect()` выбирает только `status=="active"`. [ФАКТ] `ingestion.py:59`

### Пошаговый сценарий
- **Шаг 1.** Пользователь жмёт Pause/Play → `apiPost('/sources/{id}/toggle')` → `reload()`. [ФАКТ] `collection/page.tsx:54-57`
- **Шаг 2.** Backend `db.get(Source,id)`; нет → 404. [ФАКТ] `ingest.py:37-39`
- **Шаг 3.** Инверсия статуса, `commit`. [ФАКТ] `ingest.py:40-41`
- **Шаг 4.** Ответ `{"id","status"}`; фронт перерисовывает. [ФАКТ] `ingest.py:42`

### Техническая реализация
- **API:** `POST /api/sources/{source_id}/toggle`; path `source_id:str`; тело отсутствует. [ФАКТ] `ingest.py:35-36`
- **Ответ:** `{"id":str,"status":"active"|"paused"}`. [ФАКТ] `ingest.py:42`
- **Бизнес-правило:** `paused` если был `active`, иначе `active` (любой иной статус → active). [ФАКТ] `ingest.py:40`
- **Таблицы:** `Source` (update). [ФАКТ]
- **События:** ActivityEvent НЕ пишется. [ФАКТ]

### Sequence Diagram
```
Пользователь -> клик Pause/Play -> apiPost(/sources/{id}/toggle)
  -> toggle_source -> db.get(Source) -> инверсия status -> commit
  <- {"id","status"} -> reload() -> перерисовка карточки
```

### Состояния
- **Начальное:** `active` или `paused`.
- **Конечное:** инвертированный статус.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| HTTP 404 "Source not found" | нет источника | HTTPException | проверить id |

### Права доступа
- Роль не проверяется; dev — синтетический admin. [ФАКТ] [ПРЕДПОЛОЖЕНИЕ] изменяющее действие без авторизации.

### Edge Cases
- **Конкурентные клики:** последний выигрывает; гонок данных нет (короткая транзакция). [ПРЕДПОЛОЖЕНИЕ]
- **Нестандартный статус:** трактуется как «не active» → станет active. [ФАКТ] `ingest.py:40`

### Пример
Источник `src_tiktok_research` active → `POST /api/sources/src_tiktok_research/toggle` → `{"id":"src_tiktok_research","status":"paused"}` → автосбор больше не выбирает этот источник.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | клик Pause | db.get+инверсия | status сменён |
| 2 | — | commit | сохранено |
| 3 | — | reload UI | бейдж «пауза» |

---

## 10. POST /ingest/run — Немедленный (синхронный) запуск сбора

### Общая информация
- **Название:** Ручной запуск симулирующего сбора.
- **Назначение:** Синхронно сгенерировать `count` новых дел через `ingestion.collect`, вернуть их id. [ФАКТ] `ingest.py:45-48`
- **Для кого:** Аналитик; кнопка «Запустить сбор сейчас». [ФАКТ] `collection/page.tsx:42-52, 74-77`
- **Где:** `POST /api/ingest/run`; UI `collection/page.tsx`.

### Бизнес-логика
- Демонстрирует «живой» поток новых кейсов; реиспользует пул сущностей, чтобы новые дела связывались в те же фрод-сети. [ФАКТ] `ingestion.py:8-9, 52-89`
- Это **симулятор**, не реальный коллектор: данные синтезируются из `CATEGORY_TEMPLATES`/`CITIES` со случайностью. [ФАКТ] `ingestion.py:61, 74-91`

### Пошаговый сценарий
- **Шаг 1.** Фронт `apiPost('/ingest/run?count=3', {})`, `setRunning(true)`. [ФАКТ] `collection/page.tsx:43-45`
- **Шаг 2.** Backend `collect(n=count, source_id, actor="analyst")`. [ФАКТ] `ingest.py:48`
- **Шаг 3.** `collect` проверяет cap только для auto-collector (для analyst — нет cap-блока). [ФАКТ] `ingestion.py:45-50`
- **Шаг 4.** Проверка готовности: нужны accounts и entity_pool, иначе `not_ready`. [ФАКТ] `ingestion.py:55-57`
- **Шаг 5.** Цикл n: выбор source (active)/account/category/template/city, формирование transcript, `analyze(network_signal)`, создание Video+Case, привязка `CaseEntity`, оценка алертов (`evaluate_alerts`), инкремент source. [ФАКТ] `ingestion.py:67-166`
- **Шаг 6.** `commit`, возврат `{"status":"ok","created":[...],"count","total_videos"}`. [ФАКТ] `ingestion.py:168-171`
- **Шаг 7.** Фронт показывает ссылки на новые дела, `reload()`+`reloadActivity()`. [ФАКТ] `collection/page.tsx:46-49, 92-106`

### Техническая реализация
- **API:** `POST /api/ingest/run`; query `count:int(1..20)=3`, `source_id:str|None`. [ФАКТ] `ingest.py:46`
- **Ответ:** `{"status":"ok","created":["CASE-2026-..."],"count":N,"total_videos":M}` либо `{"status":"not_ready"}`/`{"status":"disabled"}`/`{"status":"capped",...}`. [ФАКТ] `ingestion.py:46-57, 170-171`
- **Валидации:** `count` ge=1/le=20. [ФАКТ] `ingest.py:46`
- **Бизнес-правила:** auto-cap (220) только для `auto-collector`; для `analyst` cap не применяется. [ФАКТ] `ingestion.py:49`
- **Таблицы:** `Video`, `Case`, `CaseEntity`, `Source`, `Account`, `Entity`, `ActivityEvent`. [ФАКТ]
- **Очереди:** нет — синхронно (та же функция, что и в Celery-таске). [ФАКТ] `ingest.py:48`
- **События:** `ActivityEvent(kind="ingest")` на каждый кейс + `kind="alert"` при срабатывании watchlist. [ФАКТ] `ingestion.py:150-152, 159-165`
- **Интеграции:** `pipeline.analyze`, `alerting.evaluate`. [ФАКТ] `ingestion.py:113, 148`

### Sequence Diagram
```
Пользователь -> клик «Запустить сбор» -> apiPost(/ingest/run?count=3)
  -> run_ingest -> collect(n=3, actor="analyst")
     -> проверка accounts/entity_pool
     -> цикл: analyze() -> Video/Case/CaseEntity
        -> evaluate_alerts -> ActivityEvent(alert)
        -> ActivityEvent(ingest)
     -> commit
  <- {"status":"ok","created":[...],"count":3}
  -> UI: ссылки на дела + reload
```

### Состояния
- **Начальное:** `running=false`.
- **Промежуточные:** `running=true`; flush видео/кейсов.
- **Конечное:** `ok`+созданные дела / `not_ready` / `disabled` / `capped`; `running=false`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| `{"status":"not_ready"}` | нет accounts или entity | HTTP200 | засеять БД (seed) |
| `{"status":"disabled"}` | runtime-флаг autocollect off (только для auto-collector) | HTTP200 | для analyst не наступает |
| `{"status":"capped"}` | total_videos≥cap (только auto-collector) | HTTP200 | — |
| 422 | count вне 1..20 | FastAPI | исправить |

### Права доступа
- Роль не проверяется; actor жёстко = `"analyst"`. В dev — синтетический admin. [ФАКТ] `ingest.py:48`

### Edge Cases
- **Пустая БД:** `not_ready`. [ФАКТ] `ingestion.py:55-57`
- **source_id указан, но не active:** `db.get(Source, source_id)` вернёт его независимо от статуса (фильтр active применяется только при случайном выборе). [ФАКТ] `ingestion.py:68-72`; [ПРЕДПОЛОЖЕНИЕ] можно собрать с paused-источника по явному id.
- **Конкурентные запуски:** недетерминированный `random.Random()`; id кейсов `cidx+k` от `Case.count()` — при параллельных run возможна коллизия `CASE-2026-XXXX` (нет `while`-защиты, в отличие от `create_video_case`). [ФАКТ] `ingestion.py:60-61, 121`; [ПРЕДПОЛОЖЕНИЕ] риск IntegrityError при гонке.
- **Деградация:** не зависит от внешних ключей (симуляция всегда доступна при наличии seed).

### Пример
`POST /api/ingest/run?count=3` (БД засеяна) → создано `CASE-2026-0101..0103`, по одному ActivityEvent на дело, 1 alert (совпал watchlist по кошельку) → `{"status":"ok","created":["CASE-2026-0101","CASE-2026-0102","CASE-2026-0103"],"count":3,"total_videos":104}` → UI показывает 3 кликабельных дела.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | клик «Запустить сбор» | collect(n=3) | старт |
| 2 | — | analyze×3, Case×3 | новые дела |
| 3 | — | alerts+ActivityEvent | активность/алерты |
| 4 | — | commit | created ids в UI |

---

## 11. GET /activity — Лента активности

### Общая информация
- **Название:** Журнал событий (activity feed).
- **Назначение:** Вернуть последние `ActivityEvent` (опц. фильтр по `kind`), питает «Активность в реальном времени». [ФАКТ] `ingest.py:51-65`, `collection/page.tsx:29, 175-197`
- **Для кого:** Аналитик/админ.
- **Где:** `GET /api/activity`; UI блок на странице collection.

### Бизнес-логика
- Прозрачность сбора/ревью: каждое ingest/alert/review-событие отражается лентой. [ФАКТ] `models.py:209-218`

### Пошаговый сценарий
- **Шаг 1.** Фронт `useApi('/activity?limit=30')`, рефреш каждые 8с. [ФАКТ] `collection/page.tsx:29, 34-40`
- **Шаг 2.** Backend `db.query(ActivityEvent)`, опц. `filter(kind)`, `order_by(created_at desc).limit(limit)`. [ФАКТ] `ingest.py:53-56`
- **Шаг 3.** Сериализация items. [ФАКТ] `ingest.py:57-64`
- **Шаг 4.** Фронт рисует таймлайн с цветовой кодировкой по kind и ссылками на дела. [ФАКТ] `collection/page.tsx:175-197`

### Техническая реализация
- **API:** `GET /api/activity`; query `kind:str|None`, `limit:int=40` (на фронте `?limit=30`). [ФАКТ] `ingest.py:51-52`
- **Ответ:** `{"items":[{"id","kind","actor","case_id","message","meta","created_at"}]}`. [ФАКТ] `ingest.py:57-64`
- **Таблицы:** `ActivityEvent` (read). [ФАКТ]

### Sequence Diagram
```
CollectionPage -> useApi("/activity?limit=30")
  -> activity() -> db.query(ActivityEvent).order_by(created_at desc).limit
  <- {"items":[...]}
  -> рендер таймлайна (цвет по kind, ссылки на case_id)
```

### Состояния
- read-only; `200`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| пустой items | нет событий | UI: «Активность пока отсутствует» | запустить сбор |
| `limit` отрицательный | не валидируется (нет ge) | `.limit(neg)` может дать пусто | [ПРЕДПОЛОЖЕНИЕ] добавить ge=1 |

### Права доступа
- Роль не проверяется; dev — синтетический admin. [ФАКТ]

### Edge Cases
- **Фильтр kind:** `?kind=ingest` сужает до ingest-событий. [ФАКТ] `ingest.py:54-55`
- **Большой limit:** без верхней границы (нет le) — потенциально тяжёлый запрос. [ФАКТ] `ingest.py:52`; [ПРЕДПОЛОЖЕНИЕ] стоит ограничить.

### Пример
`GET /api/activity?limit=30` → `{"items":[{"id":920,"kind":"ingest","actor":"auto-collector","case_id":"CASE-2026-0103","message":"Собрано видео (Инвестиционное мошенничество) ...","meta":{"risk":81,...},"created_at":"2026-06-18T10:02:00"}, ...]}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | открыть /collection | GET /activity | лента событий |
| 2 | каждые 8с | повтор | live-таймлайн |

---

## 12. Celery: app.tasks.collect_videos + beat auto-collect

### Общая информация
- **Название:** Фоновый автономный сбор + расписание Celery beat.
- **Назначение:** Периодически (каждые `autocollect_interval_seconds`) запускать `collect(n=2, actor="auto-collector")` для непрерывного потока кейсов. [ФАКТ] `celery_app.py:27-32`, `tasks.py:67-72`
- **Для кого:** Система (без участия пользователя); видно в UI как «онлайн»-лента. [ФАКТ] `collection/page.tsx:33`
- **Где:** Задача `app.tasks.collect_videos` (`tasks.py:67`); расписание `celery_app.py:27-32`; запуск worker'а с `-B` (embedded beat). [ФАКТ] `celery_app.py:25`

### Бизнес-логика
- Имитирует «always-on» краулеры: новые дела появляются сами, связываясь в существующие фрод-сети. [ФАКТ] `ingestion.py:2-9`
- Включается только при `settings.autocollect_enabled` (статичный конфиг при построении beat_schedule). [ФАКТ] `celery_app.py:27`

### Пошаговый сценарий
- **Шаг 1.** При старте `celery_app` собирает `beat_schedule`: если `autocollect_enabled` → задача `collect_videos` с `schedule=interval`, `kwargs={"n":2}`. [ФАКТ] `celery_app.py:26-32`
- **Шаг 2.** Beat по таймеру ставит задачу в Redis-брокер. [ФАКТ] `celery_app.py:10-13`
- **Шаг 3.** Worker берёт `collect_videos(n=2)` → `from app.ingestion import collect`. [ФАКТ] `tasks.py:70-72`
- **Шаг 4.** `collect` для `auto-collector` дополнительно проверяет runtime-флаг `get_bool(db,"autocollect_enabled", default)` → если выключен, `{"status":"disabled"}`. [ФАКТ] `ingestion.py:45-46`
- **Шаг 5.** Проверка cap: `total_videos≥autocollect_video_cap` → `{"status":"capped"}`. [ФАКТ] `ingestion.py:48-50`
- **Шаг 6.** Иначе генерация 2 дел (как в /ingest/run), `commit`. [ФАКТ] `ingestion.py:67-171`

### Техническая реализация
- **Задача:** `@celery.task(name="app.tasks.collect_videos") collect_videos(n=2, source_id=None)`. [ФАКТ] `tasks.py:67-72`
- **Брокер/бэкенд:** Redis (`settings.redis_url`). [ФАКТ] `celery_app.py:10-13`, `config.py:14`
- **Расписание:** `float(autocollect_interval_seconds)`=120с по умолчанию. [ФАКТ] `celery_app.py:30`, `config.py:32`
- **Сериализация:** json; `result_expires=3600`; UTC. [ФАКТ] `celery_app.py:15-23`
- **Параллельно в beat:** `daily-digest`, `scan-and-notify` (если `digest_enabled`). [ФАКТ] `celery_app.py:33-41`
- **Таблицы:** те же, что у `/ingest/run`. [ФАКТ]
- **События:** `ActivityEvent(kind="ingest", actor="auto-collector")`. [ФАКТ] `ingestion.py:159-165`
- **Двойной gate:** статичный `settings.autocollect_enabled` (включает расписание) + runtime `settings_store.get_bool` (включает фактический сбор) — позволяет выключать автосбор в рантайме без рестарта. [ФАКТ] `celery_app.py:27` + `ingestion.py:45`

### Sequence Diagram
```
Celery Beat (таймер каждые 120с) -> Redis broker -> Worker
  -> collect_videos(n=2) -> collect(actor="auto-collector")
     -> get_bool(autocollect_enabled)? нет -> {"status":"disabled"}
     -> total_videos>=cap? -> {"status":"capped"}
     -> analyze×2 -> Video/Case/CaseEntity/ActivityEvent -> commit
  -> результат в Redis backend (expires 1h)
  -> (UI видит новые дела через /activity и /sources polling)
```

### Состояния
- **Начальное:** ожидание тика.
- **Промежуточные:** задача в очереди → выполняется.
- **Конечное:** `ok`(created) / `disabled` / `capped` / `not_ready`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| `disabled` | runtime-флаг выключен | задача завершается no-op | включить через settings_store |
| `capped` | достигнут video_cap (220) | стоп генерации | увеличить cap/очистить |
| `not_ready` | пустая БД | no-op | seed |
| задача не запускается | `autocollect_enabled=false` на старте | расписание не создано | включить env + рестарт worker |
| broker недоступен | Redis down | задача не доставляется | поднять Redis |

### Права доступа
- Системная задача; actor=`auto-collector`; пользовательских ролей нет. [ФАКТ] `tasks.py:72`

### Edge Cases
- **Рантайм-выключение:** beat продолжит ставить задачи, но `collect` отдаёт `disabled` (дешёвый no-op). [ФАКТ] `ingestion.py:45-46`
- **Cap-петля:** после достижения cap каждый тик возвращает `capped`. [ФАКТ] `ingestion.py:48-50`
- **Конкурентность beat + ручной /ingest/run:** оба зовут `collect` с разными `SessionLocal`; коллизия `CASE-id` возможна (нет while-guard в `ingestion.collect`). [ФАКТ] `ingestion.py:121`; [ПРЕДПОЛОЖЕНИЕ] риск IntegrityError.
- **Деградация:** симуляция не зависит от внешних ключей.

### Пример
Worker запущен с `-B`, `autocollect_enabled=true`, interval=120. Каждые 2 минуты создаётся 2 дела; при 218 видео следующий тик создаёт 2 (всего 220), далее тики → `{"status":"capped","videos":220}`. На странице collection лента «онлайн» показывает новые ingest-события без перезагрузки.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | (нет) | beat ставит задачу каждые 120с | задача в Redis |
| 2 | (нет) | worker: collect(n=2) | проверка флага/cap |
| 3 | (нет) | analyze×2, Case×2, commit | новые дела |
| 4 | наблюдает ленту | polling /activity,/sources | live-обновление UI |

---

## Служебные функции инфраструктуры (общие для коллекторов)

### persist_raw (collectors/__init__.py:35-46) [ФАКТ]
Сохраняет вербатим-payload в `raw_payloads` (flush, без commit — транзакция у вызывающего). Не-dict payload оборачивается в `{"value":...}`. Edge: пустой `external_id` → `""`.

### create_video_case (collectors/__init__.py:119-327) [ФАКТ]
Ключевая функция превращения нормализованного item в `Video`+`Case`+`CollectedVideo`+`Entity`/`CaseEntity`+`ActivityEvent`:
- **Generic-guard:** без транскрипта и при короткой/типовой подписи → `{"skipped":true, "reason":"контент недоступен..."}` без создания кейса. [ФАКТ] `__init__.py:142-151`
- **OpenAI re-assess:** если `openai_llm.available()` и режим `real` — переопределяет category/risk/severity; для не-fraud принудительно снижает risk≤20, severity=low, P4. [ФАКТ] `__init__.py:198-228`
- **Честные пустые поля:** `ocr_evidence/detected_objects/audio_markers=[]` (собранное видео не проходило покадровый анализ). [ФАКТ] `__init__.py:232-234`
- **Уникальность id:** `vid_NNN`/`CASE-YYYY-NNNN` с while-guard. [ФАКТ] `__init__.py:160-163, 238-240`
- **Edge:** дедуп по external_id отсутствует — повторные сборы создают дубли. [ПРЕДПОЛОЖЕНИЕ]

### _resolve / _invoke (collectors.py:25-64) [ФАКТ]
Defensive-резолюция модуля коллектора: ImportError/любая ошибка → `disabled`/`error` без 500; TypeError (несовпадение сигнатуры стаба) → `disabled`. Гарантирует, что роутер не падает при отсутствии модуля.

### _ensure_collector_account (collectors/__init__.py:63-89) [ФАКТ]
Переиспользует/создаёт `Account` по `(platform, username)`; авто-аккаунт `acc_{platform}_{username}` с bio «Auto-created from … collector». Связывает собранное видео с аккаунтом для графа.

### cookies_from_env / playwright_proxy (collectors/__init__.py:95-116) [ФАКТ]
Поддержка обхода логин-стен: residential proxy из `PLAYWRIGHT_PROXY`, cookies из `IG_COOKIES`/`TIKTOK_COOKIES` (вставка авторизованной сессии).

---

## Сводные наблюдения по домену (кросс-функциональные) [ПРЕДПОЛОЖЕНИЕ, на базе фактов кода]
1. **Два контура «сбора»:** реальные коллекторы (создают кейсы только из настоящего контента) и симулятор `collect()` (синтетические кейсы). UI-кнопка «Запустить сбор сейчас» вызывает именно симулятор `/ingest/run`, а не реальные коллекторы. [ФАКТ] `collection/page.tsx:45`
2. **Отсутствие авторизации на уровне эндпоинтов домена:** ни collectors-, ни ingest-роутер не используют `require_role`; защита возможна только глобальным auth-middleware при `AUTH_ENABLED=true`.
3. **Расхождение источника правды по autocollect:** `/sources` показывает статичный `settings`, а фактическое выполнение читает runtime `settings_store.get_bool`. [ФАКТ] `ingest.py:28` vs `ingestion.py:45`
4. **Отсутствие дедупликации** собранных видео по `external_id` во всех реальных коллекторах и риск коллизии `CASE-id` в `ingestion.collect` при конкуренции. [ФАКТ/ПРЕДПОЛОЖЕНИЕ]
5. **Telegram-коллектор — особняк:** пишет только `RawPayload`+`Entity`, не создаёт Video/Case и не пишет `ActivityEvent`, поэтому его сборы не появляются в ленте `/activity`. [ФАКТ] `telegram.py`

Релевантные файлы: `/var/www/ai-media-watch/backend/app/routers/collectors.py`, `/var/www/ai-media-watch/backend/app/routers/ingest.py`, `/var/www/ai-media-watch/backend/app/collectors/__init__.py`, `/var/www/ai-media-watch/backend/app/collectors/{youtube,telegram,instagram,tiktok}.py`, `/var/www/ai-media-watch/backend/app/ingestion.py`, `/var/www/ai-media-watch/backend/app/tasks.py`, `/var/www/ai-media-watch/backend/app/celery_app.py`, `/var/www/ai-media-watch/backend/app/capabilities.py`, `/var/www/ai-media-watch/backend/app/models_collect.py`, `/var/www/ai-media-watch/backend/app/models.py`, `/var/www/ai-media-watch/backend/app/config.py`, `/var/www/ai-media-watch/frontend/app/collection/page.tsx`.


---

## Домен: Ручной ввод, пакетная загрузка и загрузка медиа (Vision)

Домен охватывает четыре пользовательских действия аналитика по самостоятельному пополнению базы кейсов: создание аккаунта вручную, добавление одиночного поста/видео по тексту, пакетный импорт постов (JSON/CSV) и загрузку медиафайла (изображение/аудио) с распознаванием через OpenAI Vision/Whisper. Все «постовые» пути сходятся к единому конвейеру `app.pipeline.analyze` и далее к созданию `Case` + NER + оповещений + события активности.

Все эндпоинты регистрируются с префиксом `/api` ([ФАКТ] `backend/app/main.py:244,250`), то есть фактические пути — `/api/manual/account`, `/api/manual/post`, `/api/manual/batch`, `/api/media/upload`.

Общая для домена особенность прав доступа: ни один из четырёх роутеров не импортирует и не использует `get_current_user`/`require_role` ([ФАКТ] — в `manual.py`, `batch.py`, `media.py` нет импортов из `app.security.auth`; grep по auth-зависимостям возвращает только `main.py`, `routers/auth.py`, `routers/gdpr.py`). Следовательно, при `AUTH_ENABLED=false` (значение по умолчанию, `backend/app/security/auth.py:8-9,279`) запросы обслуживает синтетический admin, а при `AUTH_ENABLED=true` доступ ограничивается лишь глобальным `AuditMiddleware`/rate-limiting ([ФАКТ] `main.py:198-211`), но не ролевой проверкой на уровне самих эндпоинтов [ПРЕДПОЛОЖЕНИЕ: проверки ролей для этих маршрутов отсутствуют].

---

## 1. POST /manual/account — Ручное создание аккаунта

### Общая информация
- **Название:** Создание аккаунта вручную (`create_account`).
- **Назначение:** Завести в системе наблюдаемый аккаунт соцсети, к которому затем привязываются посты/кейсы.
- **Для кого:** Аналитик (роль analyst/admin; в dev-режиме — синтетический admin).
- **Где расположен:** Backend `backend/app/routers/manual.py:72-97`; Frontend — вкладка «Добавить аккаунт», компонент `AccountForm` в `frontend/app/manual/page.tsx:72-134`.

### Бизнес-логика
- Решает задачу регистрации субъекта расследования до/без поста: аналитик вносит профиль, который видел вручную (имя, платформа, подписчики, гео, верификация, bio).
- Используется, когда нужно подготовить аккаунт под будущие посты или просто зафиксировать подозрительный профиль.
- Поддерживает процесс ведения досье на аккаунты и последующего пересчёта `avg_risk` при добавлении постов.

### Пошаговый сценарий
1. **Пользователь** заполняет форму (имя пользователя обязательно), жмёт «Создать аккаунт».
   - Интерфейс: кнопка `disabled` пока `username` пуст (`page.tsx:117`).
   - Frontend: `apiPost("/manual/account", {...f, followers: Number(f.followers)})` (`page.tsx:84`).
   - Backend: `create_account` нормализует `username` (`strip().lstrip("@")`, `manual.py:74`), при пустом — `HTTPException(400)`.
   - Проверки: дубликат по `Account.username` (`manual.py:77`) → возвращает `{"status":"exists"}` без создания.
   - Сохранение: новый `Account` с id вида `acc_000` через advisory-lock-генератор `_next_id` (`manual.py:28-44,80-92`); `ActivityEvent(kind="system", actor="manual")` (`manual.py:94`); `db.commit()`.
   - Ограничения: `followers=max(0,...)`; платформа валидируется по списку `PLATFORMS`, иначе принудительно `TikTok` (`manual.py:84`).
2. **Система** возвращает `{status, id, username, platform}`; Frontend показывает ссылку на `/accounts/{id}` (`page.tsx:122-130`).

### Техническая реализация
- **API:** `POST /api/manual/account`.
- **Тело (Pydantic `AccountBody`, `manual.py:61-69`):** `username:str` (обяз.), `display_name?`, `platform="TikTok"`, `followers:int=0`, `country=""`, `city=""`, `verified:bool=False`, `bio=""`.
- **Ответ:** при создании `{"status":"created","id","username","platform"}`; при дубле `{"status":"exists","id","username"}`.
- **Валидации:** Pydantic-типы + ручная проверка непустого username + клиппинг followers + whitelist платформ.
- **Бизнес-правила:** id-генерация под `pg_advisory_xact_lock(hashtext(prefix))` (`manual.py:34`) — сериализация выдачи PK; `display_name` дефолтится в username.
- **Таблицы/модели:** `accounts` (`Account`, `models.py:24`), `activity_events` (`ActivityEvent`, `models.py:209`).
- **Очереди:** нет (синхронно). **Neo4j/OpenAI/коллекторы:** не вызываются.
- **События:** один `ActivityEvent` kind=`system`.

### Sequence Diagram
```
Аналитик -> AccountForm (page.tsx) : заполняет форму, "Создать"
AccountForm -> apiPost : POST /api/manual/account
apiPost -> create_account (manual.py) : AccountBody
create_account -> Postgres : SELECT по username (дубликат?)
alt дубликат
  create_account -> AccountForm : {status:"exists", id}
else
  create_account -> Postgres : advisory_lock + INSERT Account + ActivityEvent + COMMIT
  create_account -> AccountForm : {status:"created", id, username}
end
AccountForm -> Аналитик : ссылка на /accounts/{id}
```

### Состояния
- Начальное: форма пустая, аккаунта нет.
- Промежуточные: `busy=true` (спиннер); транзакция открыта (advisory-lock держится до commit).
- Конечное: `created` (новая строка) или `exists` (без изменений).

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| 400 «Укажите имя пользователя» | пустой/только `@`/пробелы username | `HTTPException(400)` (`manual.py:76`) | ввести username |
| `status:"exists"` | username уже в базе | возврат существующего, без создания | при необходимости открыть существующий аккаунт |
| 422 | нарушение типов Pydantic (`followers` не число) | FastAPI validation error | исправить тип на фронте (`Number()`) |
| 500 | сбой БД/коммита | необработанное исключение → 500 [ПРЕДПОЛОЖЕНИЕ] | повтор |

### Права доступа
- analyst/admin; viewer [ПРЕДПОЛОЖЕНИЕ: не ограничен — ролевой проверки нет]. Dev `AUTH_ENABLED=false` → синтетический admin.

### Edge Cases
- Пустые данные: username пуст → 400; остальные поля имеют дефолты.
- Некорректные: неизвестная платформа → `TikTok`; отрицательные followers → 0.
- Дубликаты: идемпотентность по username (`exists`).
- Конкурентность: advisory-lock на префиксе `acc_` исключает гонку PK; но проверка дубля по username вне уникального индекса — теоретически возможна гонка двух одинаковых username [ПРЕДПОЛОЖЕНИЕ].
- Деградация: capability-gating неприменим (нет внешних провайдеров).

### Пример
Ввод: `{"username":"@profit_vip","platform":"Telegram","followers":5000,"verified":false}`. Ответ: `{"status":"created","id":"acc_007","username":"profit_vip","platform":"Telegram"}`. Активность: «Добавлен аккаунт @profit_vip (Telegram) вручную».

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Заполняет форму | валидация username | форма готова |
| 2 | «Создать аккаунт» | проверка дубля, advisory-lock, INSERT | `acc_NNN` + ActivityEvent |
| 3 | — | commit | ссылка на /accounts/{id} |

---

## 2. POST /manual/post — Ручное добавление поста/видео и создание кейса

### Общая информация
- **Название:** Ручной ввод поста (`create_post`, `manual.py:117-307`).
- **Назначение:** Прогнать вставленный текст/субтитры/расшифровку через полный конвейер анализа и создать кейс.
- **Для кого:** Аналитик.
- **Где расположен:** Backend `manual.py:117`; Frontend `PostForm` (`page.tsx:136-271`).

### Бизнес-логика
- Решает главную задачу домена: превратить произвольный текст в полноценный кейс с риском/категорией/сущностями/оповещениями — так же, как при автоматическом сборе (`collectors/__init__.create_video_case`).
- Используется, когда аналитик вручную нашёл подозрительный пост и хочет зафиксировать его и оценить.
- Поддерживает: ведение кейсов, графа сущностей (NER), watchlist-оповещений, статистики источника и среднего риска аккаунта.

### Пошаговый сценарий
1. **Пользователь** вставляет текст (обязателен), опц. выбирает аккаунт из базы или вводит ник, метрики, ссылку, гео; жмёт «Проанализировать и создать кейс». Кнопка `disabled` пока `transcript` пуст (`page.tsx:213`). Frontend взаимоисключает `account_id`/`username` (`page.tsx:152-153`).
2. **Backend** проверяет непустой `transcript` (иначе 400, `manual.py:119-120`).
3. **Определение аккаунта** (`manual.py:122-147`): по `account_id` → по `username` (поиск/создание) → fallback `acc_manual`.
4. **Источник:** `_manual_source` создаёт/берёт `src_manual` (`manual.py:47-57`).
5. **Дата публикации:** парсинг ISO `publish_date`, при ошибке `utcnow()` (`manual.py:151-153`).
6. **Создание Video** (`manual.py:156-176`): `vid_NNN`, `analysis_status="analyzed"`, `language="ru"`, url по умолчанию `https://manual/{vid_id}`, клиппинг метрик, `duration_seconds=max(5,...)`.
7. **Анализ:** `analyze({...})` (`manual.py:179-183`, `pipeline.py:240`).
8. **Честная LLM-оценка** (`manual.py:187-221`): если `openai_llm.available()` и `mode=="real"` — переопределяет `category/risk/severity/summary/indicators`; для не-fraud понижает риск до ≤20, severity=low, P4, очищает факторы и формирует «низкий риск» вердикт; иначе формирует вердикт по категории.
9. **Очистка медиа-полей** (текстовый пост): `timeline/ocr_evidence/audio_markers/subtitles = []` (`manual.py:223-228`).
10. **Создание Case** `CASE-2026-NNNN` (`manual.py:229-245`) с разбивкой риска по каналам.
11. **NER + связи:** `ner.create_relationships(db, case_id, result.entities)` (`manual.py:250`, `ner.py:568`).
12. **Оповещения:** `evaluate_alerts(...)` (`alerting.py:47`); на каждый алерт — `ActivityEvent(kind="alert", actor="watchlist")` (`manual.py:256-263`).
13. **Статистика источника:** `collected+=1`, `flagged+=1 if risk>=70`, `last_run` (`manual.py:265-267`); `ActivityEvent(kind="ingest", actor="manual")`.
14. **Пересчёт `avg_risk` аккаунта** по всем кейсам его видео (`manual.py:276-278`); `db.commit()`.
15. **Manipulation index** (после commit, `manual.py:283-292`) — опционально из `app.intel_metrics`.
16. **Ответ** с `case_id/video_id/account_id/risk_score/manipulation_index/category/severity/confidence/entities/summary`.

### Техническая реализация
- **API:** `POST /api/manual/post`.
- **Тело (`PostBody`, `manual.py:101-114`):** `transcript:str` (обяз.), `title?`, `platform="TikTok"`, `account_id?`, `username?`, `url?`, `views/likes/shares:int=0`, `duration_seconds:int=45`, `publish_date?`, `city/country=""`.
- **Ответ:** см. `manual.py:294-307`.
- **Валидации:** Pydantic + ручная (`transcript.strip()`), клиппинг метрик (`max(0,...)`, `max(5, duration)`), валидация платформы только косвенно (записывается как есть в Video, но в Account-ветке — нет whitelist здесь). ISO-дата с try/except.
- **Бизнес-правила:** единый конвейер; LLM-перезапись результата; для безвредного текста — «без признаков мошенничества».
- **Таблицы/модели:** `accounts`, `videos` (`Video`, `models.py:64`), `cases` (`Case`, `models.py:97`), `sources` (`Source`, `models.py:192`), `activity_events`; косвенно entity-таблицы через NER.
- **Очереди (Celery):** нет — анализ синхронный в запросе.
- **Интеграции:** OpenAI (`openai_llm.assess`, `openai_llm.py:159`), NER (`ner.py`), alerting; `intel_metrics.manipulation_index`. Neo4j — только если `ner.create_relationships` его задействует [ПРЕДПОЛОЖЕНИЕ].

### Sequence Diagram
```
Аналитик -> PostForm : transcript + метрики, "Проанализировать"
PostForm -> apiPost : POST /api/manual/post (PostBody)
create_post -> Postgres : resolve/INSERT Account, ensure src_manual, INSERT Video(flush)
create_post -> pipeline.analyze : текст
create_post -> openai_llm.assess : (если available) переоценка
create_post -> Postgres : INSERT Case(flush)
create_post -> ner.create_relationships : сущности -> граф/Entity
create_post -> alerting.evaluate : watchlist -> ActivityEvent(alert)
create_post -> Postgres : update Source, avg_risk, ActivityEvent(ingest), COMMIT
create_post -> intel_metrics.manipulation_index : (опц.)
create_post -> PostForm : {case_id, risk_score, category, entities,...}
PostForm -> Аналитик : карточка результата + ссылка /cases/{case_id}
```

### Состояния
- Начальное: текст не введён.
- Промежуточные: `busy="Анализ…"`; Video создан (flush) до Case; LLM-оценка применена/нет.
- Конечное: `Case` open/unreviewed, аккаунт с обновлённым avg_risk, источник инкрементирован.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| 400 «Добавьте текст…» | пустой transcript | `HTTPException(400)` (`manual.py:120`) | ввести текст |
| 422 | неверные типы PostBody | FastAPI validation | поправить типы |
| LLM не применился | нет ключа/ошибка `assess` | `logger.warning`, остаётся эвристика (`manual.py:220-221`) | задать `OPENAI_API_KEY` |
| NER упал | исключение `create_relationships` | warning, `entity_values=[]` (`manual.py:253-254`) | проверить NER/Neo4j |
| alerting упал | исключение `evaluate` | warning, кейс создаётся (`manual.py:262-263`) | проверить watchlist |
| manipulation_index None | нет модуля `intel_metrics` | `None` в ответе (`manual.py:291-292`) | установить модуль |
| 500 | сбой БД/commit | исключение → 500 [ПРЕДПОЛОЖЕНИЕ] | повтор |

### Права доступа
- analyst/admin (dev: синтетический admin). Ролевой проверки на эндпоинте нет → viewer формально не заблокирован [ПРЕДПОЛОЖЕНИЕ].

### Edge Cases
- Пустой transcript → 400. Только пробелы → 400.
- Нет ни account_id, ни username → fallback `acc_manual` (`manual.py:138-147`).
- Некорректная `publish_date` → `utcnow()`.
- Дубликаты: один и тот же текст создаёт новый кейс каждый раз (нет дедупликации по содержимому) [ФАКТ — отсутствует проверка].
- Конкурентность: advisory-lock на префиксах `acc_/vid_/CASE-2026-` сериализует генерацию id.
- Деградация без OpenAI: остаётся эвристический результат `analyze`; capability-gating через `openai_llm.available()`.

### Пример
Ввод: `{"transcript":"Гарантированный доход 20% в день! Пиши @profit_vip","platform":"Telegram","username":"@profit_vip","views":12000}`. Результат: создан `acc_NNN` (если новый), `vid_NNN`, `CASE-2026-0012`, risk≈85, category=`investment_fraud`, entities=`["@profit_vip"]`, активность ingest + возможный alert.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Вставляет текст/метрики | валидация transcript | форма готова |
| 2 | «Проанализировать» | resolve аккаунт, Video, analyze, (LLM) | кейс рассчитан |
| 3 | — | Case + NER + alerts + источник + avg_risk + commit | `CASE-2026-NNNN` |
| 4 | Открывает кейс | — | переход /cases/{id} |

---

## 3. POST /manual/batch — Пакетный импорт постов (JSON/CSV)

### Общая информация
- **Название:** Пакетный импорт (`batch_import`, `batch.py:68-155`).
- **Назначение:** Создать множество кейсов за один вызов из JSON `{items:[...]}` или multipart CSV.
- **Для кого:** Аналитик.
- **Где расположен:** Backend `backend/app/routers/batch.py`; Frontend `BatchForm` (`page.tsx:545-728`).

### Бизнес-логика
- Решает задачу массового заведения кейсов (выгрузка наблюдений из таблиц/других систем).
- Используется при разовом импорте подборок подозрительных постов.
- Каждый элемент проходит ровно тот же путь, что `create_post` — переиспользует функцию напрямую (`batch.py:19,131`).

### Пошаговый сценарий
1. **Пользователь** выбирает режим JSON или CSV (`page.tsx:546`); в JSON правит шаблон, в CSV загружает файл; жмёт «Импортировать».
2. Frontend: CSV → `apiUpload("/manual/batch", FormData(file))` (`page.tsx:561`); JSON → `JSON.parse` + `apiPost("/manual/batch", body)` (`page.tsx:565-571`); при невалидном JSON — локальная ошибка без запроса.
3. **Backend** разбирает вход (`batch.py:75-99`): при наличии `file` → `_parse_csv` (utf-8-sig, автоопределение `,`/`;`, нормализация ключей в lower; `batch.py:55-65`); иначе `request.json()` → `items` из dict или сам список.
4. Пустой вход → `{status:"ok", total:0, message:"Нет элементов..."}` (`batch.py:102-109`).
5. Лимит `MAX_ITEMS=200`: усечение (`batch.py:111-114`).
6. Цикл по элементам (`batch.py:120-142`): не-dict → `failed++`; `_build_post_body` (`batch.py:36-52`) собирает `PostBody` (transcript из `transcript`/`text`; username из `username`/`account`; числа через `_to_int`); при отсутствии transcript → `failed++`.
7. Для валидного — `create_post(body, db=db)` (тот же конвейер!); при успехе `created.append(case_id)`; исключение → `failed++` и `db.rollback()` (`batch.py:139-142`).
8. **Ответ:** `{status, created:[...], failed, total, processed, message}`.

### Техническая реализация
- **API:** `POST /api/manual/batch` (JSON body **или** multipart `file`).
- **Тело JSON:** `{items:[{platform,username?,title?,transcript,views?,likes?,shares?}]}` или голый массив.
- **CSV-колонки:** `platform,username,title,transcript,views,likes,shares` (transcript обязателен).
- **Ответ:** `batch.py:148-155`.
- **Валидации:** transcript обязателен на элемент; числа толерантны (`_to_int` чистит пробелы/запятые, `batch.py:27-33`); `платформа` дефолт TikTok.
- **Бизнес-правила:** лимит 200; частичный успех допустим; на ошибку элемента — rollback его транзакции, общий цикл продолжается.
- **Таблицы/модели:** те же, что у `create_post` (`accounts/videos/cases/sources/activity_events`).
- **Очереди:** нет — всё синхронно, последовательно (риск долгого ответа при 200 элементах с включённым OpenAI) [ПРЕДПОЛОЖЕНИЕ].
- **Интеграции:** наследуются от `create_post` (OpenAI, NER, alerting).

### Sequence Diagram
```
Аналитик -> BatchForm : JSON/CSV, "Импортировать"
BatchForm -> apiPost/apiUpload : POST /api/manual/batch
batch_import -> _parse_csv | request.json : items[]
loop по каждому item (<=200)
  batch_import -> _build_post_body : PostBody | None
  batch_import -> create_post : (тот же конвейер) -> Case
  alt успех: created+=case_id  else: failed++, db.rollback()
end
batch_import -> BatchForm : {created[], failed, total, processed, message}
BatchForm -> Аналитик : счётчики + список кейсов
```

### Состояния
- Начальное: данные не отправлены.
- Промежуточные: `busy="Импорт…"`; поэлементная обработка (created/failed накапливаются).
- Конечное: список созданных кейсов + число ошибок; при усечении — пометка о лимите.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP 200 всегда) |
|---|---|---|---|
| `status:"error"` парсинга | мусор вместо JSON/CSV | `{status:"error", message:"Не удалось разобрать..."}` (`batch.py:91-99`) | прислать корректный формат |
| `total:0` | пустой массив | `{status:"ok", message:"Нет элементов"}` | добавить элементы |
| элемент `failed` | нет transcript / не-dict (`batch.py:121-128`) | `failed++`, пропуск, лог | добавить колонку transcript |
| элемент исключение | сбой `create_post` | `failed++`, `db.rollback()` (`batch.py:139-142`) | проверить данные элемента |
| усечение | >200 элементов | обрабатываются первые 200, message-пометка (`batch.py:111-114,145-146`) | разбить на партии |
| некорректный JSON (frontend) | `JSON.parse` упал | локальная ошибка без запроса (`page.tsx:566-569`) | исправить JSON |

### Права доступа
- analyst/admin (dev: синтетический admin). Ролевой проверки нет.

### Edge Cases
- Пустые данные → `total:0`. 
- Некорректные числа («12 000», «1,5») → нормализуются `_to_int`.
- CSV с `;`-разделителем и BOM → корректно (utf-8-sig, автоопределение).
- Дубликаты внутри пакета → создаются как отдельные кейсы (нет дедупликации).
- Конкурентность: `db.rollback()` при ошибке элемента откатывает текущую незакоммиченную работу; успешные элементы уже закоммичены внутри `create_post` [ФАКТ — `create_post` делает свой commit].
- Деградация без OpenAI/NER — как у `create_post` (эвристика).

### Пример
JSON из шаблона (`page.tsx:527-543`): 2 элемента → ответ `{"status":"ok","created":["CASE-2026-0013","CASE-2026-0014"],"failed":0,"total":2,"processed":2,"message":"Импортировано кейсов: 2, ошибок: 0, всего получено: 2."}`.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Выбирает JSON/CSV, вводит данные | парсинг входа | items[] |
| 2 | «Импортировать» | усечение до 200, цикл create_post | created/failed |
| 3 | — | агрегирование message | сводка + список кейсов |

---

## 4. POST /media/upload — Загрузка медиа с распознаванием (Vision/Whisper)

### Общая информация
- **Название:** Загрузка медиафайла (`upload_media`, `media.py:95-401`).
- **Назначение:** Принять изображение/аудио, распознать содержимое (OpenAI Vision / Whisper, QR, phash) и создать кейс.
- **Для кого:** Аналитик.
- **Где расположен:** Backend `backend/app/routers/media.py`; Frontend `MediaForm` (`page.tsx:273-525`).

### Бизнес-логика
- Решает задачу анализа скриншотов постов/выплат и голосовых сообщений: OCR-текст, объекты, бренды казино/букмекеров, признак фейковой выплаты, ссылки из QR.
- QR — главный механизм воронки гэмблинг/крипто-схем (комментарий `qrdecode.py:1-4`); phash — для детекции перезаливов между аккаунтами (`phash.py`, таблица `media_hashes`).
- Файл-байты **не сохраняются** (`media.py:10`), только распознанный текст и phash.

### Пошаговый сценарий
1. **Пользователь** перетаскивает/выбирает файл (`image/*` или `audio/*`), опц. платформа/аккаунт/ник/подпись; жмёт «Проанализировать файл» (`page.tsx:307-328`, `accept="image/*,audio/*"`).
2. Frontend: `FormData(file, platform, caption, account_id|username)` → `apiUpload("/media/upload", fd)` (`page.tsx:311-317`).
3. **Backend** (весь блок в try, **всегда HTTP 200**, `media.py:107-108,388-401`): нормализует платформу (whitelist→TikTok), читает байты (при сбое — `b""`, `media.py:114-118`).
4. **Изображение** (`media.py:130-155`): `vision.analyze_image(data, mime)` (`vision.py:54`) → `mode/ocr_text/objects/brands/is_fake_payout/manipulation_notes/transcript_like`; затем `qrdecode.decode(data)` (`qrdecode.py:21`) — ссылки QR добавляются в `recognized` для NER.
5. **Аудио** (`media.py:156-164`): `vision.transcribe_audio(data, filename)` (`vision.py:97`, Whisper-1) → `recognized`.
6. **Сборка transcript** (`media.py:168-173`): `recognized` + `caption`; если пусто — `"Загруженный медиафайл: {filename}"`.
7. **Аккаунт/источник:** `_resolve_account` (`media.py:64-92`, fallback `acc_upload`), `_upload_source` → `src_upload` (`media.py:51-61`).
8. **Создание Video** `vid_NNN` (`media.py:180-202`): `url=https://upload/{vid_id}`, `duration_seconds=45` (аудио) или `5` (изобр.).
9. **analyze(...)** (`media.py:205-209`).
10. **Честная LLM-оценка по реально увиденному** (`media.py:215-256`): если `openai_llm.available()` и (`vision_content` или `objects`) — `assess(vision_content or title, objects)` (`openai_llm.py:159`); переопределение полей, `detected_objects` из объектов Vision (`source:"vision"`); для не-fraud — понижение риска ≤20/low/P4.
11. **Дополнение detected_objects** (`media.py:258-273`): объекты Vision (если LLM не real) и бренды как `«Бренд: X»` (source `vision-brand`).
12. **Фейковая выплата** (`media.py:276-284`): добавляет индикатор «Поддельный скриншот выплаты/баланса», поднимает риск до ≥60/high.
13. **Очистка медиа-полей** (`media.py:287-296`): timeline/subtitles/audio_markers=[]; `ocr_evidence` только если Vision реально распознал текст (до 10 строк).
14. **Создание Case** `CASE-2026-NNNN` (`media.py:298-314`).
15. **phash** (`media.py:317-326`): для изображений `_phash.phash(data)` → `MediaHash(video_id,case_id,phash,kind="image")` (`models_media.py:12`).
16. **NER + оповещения + источник + avg_risk + commit** (`media.py:329-361`) — как в manual.
17. **Сводка:** если LLM не применялся — добавляются `manipulation_notes` (`media.py:364-366`).
18. **Ответ** с `vision_mode/analysis_mode/ocr_text/objects/brands/qr_links/is_fake_payout/entities/...`.

### Техническая реализация
- **API:** `POST /api/media/upload` (multipart/form-data).
- **Поля формы (`media.py:96-105`):** `file` (обяз.), `platform="TikTok"`, `username?`, `account_id?`, `title?`, `caption?`, `views:int=0`, `likes:int=0`.
- **Ответ (успех):** `media.py:368-387`; **ответ (ошибка):** `media.py:390-401` (`status:"error"`, тоже HTTP 200).
- **Валидации:** платформа whitelist; метрики `max(0,...)`; ветвление по `content_type` (`image/`/`audio/`/прочее→fallback).
- **Бизнес-правила:** байты не персистятся; провайдеры ленивые и gated; кейс создаётся даже при полном fallback.
- **Таблицы/модели:** `accounts`, `videos`, `cases`, `sources`, `activity_events`, **`media_hashes`** (`MediaHash`).
- **Очереди (Celery):** нет — синхронно (тяжёлые Vision/Whisper-вызовы внутри запроса) [ФАКТ].
- **Интеграции:** OpenAI Vision `gpt-4o` (`vision.py:20,67`), Whisper `whisper-1` (`vision.py:107`), `openai_llm.assess`, `qrdecode`(pyzbar/libzbar0), `phash`(imagehash/Pillow), NER, alerting.
- **Capability-gating:** `vision.available()` = `OPENAI_API_KEY` + модуль `openai` (`vision.py:24`); `qrdecode.available()` = pyzbar+PIL (`qrdecode.py:17`); `phash.available()` = imagehash+PIL (`phash.py:16`). `vision.mode()` пишет `record(...)` в реестр capabilities.

### Sequence Diagram
```
Аналитик -> MediaForm : drag&drop файл + подпись, "Проанализировать файл"
MediaForm -> apiUpload : POST /api/media/upload (multipart)
upload_media -> file.read : bytes
alt image/*
  upload_media -> vision.analyze_image : ocr/objects/brands/fake_payout
  upload_media -> qrdecode.decode : qr_links -> recognized
else audio/*
  upload_media -> vision.transcribe_audio : recognized (Whisper)
end
upload_media -> Postgres : resolve Account, ensure src_upload, INSERT Video(flush)
upload_media -> pipeline.analyze : transcript
upload_media -> openai_llm.assess : (если available) переоценка по Vision
upload_media -> Postgres : INSERT Case(flush)
alt image -> phash.phash : INSERT MediaHash
upload_media -> ner.create_relationships ; alerting.evaluate -> ActivityEvent
upload_media -> Postgres : update Source, avg_risk, ActivityEvent(ingest), COMMIT
upload_media -> MediaForm : {case_id, vision_mode, ocr_text, brands, qr_links, ...}
MediaForm -> Аналитик : карточка (режим Vision/fallback, QR, бренды, кейс)
```

### Состояния
- Начальное: файл не выбран (кнопка disabled, `page.tsx:405`).
- Промежуточные: `busy="Анализ…"`; `vision_mode`∈{real,fallback}; `analysis_mode`∈{real,fallback}; Video создан до Case; MediaHash добавлен/нет.
- Конечное: `Case` open/unreviewed; при изображении возможна запись в `media_hashes`; либо `status:"error"`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| `status:"error"` | любое необработанное исключение в теле | catch-all → HTTP 200 с `error`, `case_id:null` (`media.py:388-401`) | повторить/проверить файл |
| `vision_mode:"fallback"` | нет `OPENAI_API_KEY`/модуля/ошибка Vision | анализ по подписи/имени файла (`vision.py:62-64,92-94`) | задать ключ |
| `qr_links:[]` | pyzbar/PIL недоступны или нет QR | пустой список, лог (`qrdecode.py:23-24`) | установить libzbar0/pyzbar |
| phash не записан | imagehash/PIL нет, не изображение, пустые данные | warning, кейс создаётся (`media.py:325-326`, `phash.py:21`) | установить imagehash/Pillow |
| Whisper fallback | нет ключа/ошибка | `recognized=""` → transcript из подписи/имени (`vision.py:99-101,110-112`) | задать ключ |
| пустой файл (data=b"") | сбой чтения | провайдеры возвращают fallback; transcript из filename | повторить загрузку |
| 422 | нет `file` | FastAPI (File required) | приложить файл |

### Права доступа
- analyst/admin (dev: синтетический admin). Ролевой проверки на эндпоинте нет.

### Edge Cases
- Пустые данные: файл нечитаем → `b""` → fallback-анализ имени файла.
- Некорректный тип (не image/audio) → `vision_mode="fallback"`, transcript = подпись/имя (`media.py:165-166`).
- Потеря соединения: загрузка прервётся на клиенте; на сервере при сбое чтения — fallback; общий catch-all не даёт 500.
- Дубликаты: phash в `media_hashes` позволяет последующую детекцию перезаливов (расстояние Хэмминга `phash.hamming`, `phash.py:35`), но сам эндпоинт **не блокирует** дубль — создаёт новый кейс [ФАКТ].
- Конкурентность: advisory-lock на `acc_/vid_/CASE-2026-`; `media_hashes.id` — autoincrement.
- Деградация: тройной capability-gating (Vision/QR/phash) — каждый независимо падает в fallback, кейс всё равно создаётся.

### Пример
Загружено изображение скриншота «баланс 1 250 000 ₸, выплата», подпись «лёгкие деньги», есть QR на `https://t.me/profit_vip`, есть `OPENAI_API_KEY` и pyzbar. Vision: `ocr_text="Баланс ... Вывести"`, `brands=["Aviator"]`, `is_fake_payout=true`, QR→`qr_links=["https://t.me/profit_vip"]`. assess→fraud, category=`gambling`, risk=78 (либо ≥60 из-за fake_payout). Ответ: `{"status":"ok","case_id":"CASE-2026-0015","vision_mode":"real","analysis_mode":"real","brands":["Aviator"],"qr_links":["https://t.me/profit_vip"],"is_fake_payout":true,...}`; в `media_hashes` — строка с phash; entity `https://t.me/profit_vip` извлечён NER.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Выбирает файл + подпись | чтение байт, ветвление по типу | bytes готовы |
| 2 | «Проанализировать файл» | Vision/Whisper + QR + сборка transcript | recognized + qr_links |
| 3 | — | analyze + (LLM) + объекты/бренды/fake_payout | риск/категория |
| 4 | — | Case + phash(MediaHash) + NER + alerts + источник + commit | `CASE-2026-NNNN` |
| 5 | Смотрит карточку | возврат vision_mode/ocr/brands/qr | переход /cases/{id} |

---

## Служебные функции домена (общие)

- **`_next_id` (`manual.py:28-44`, `media.py:34-48`):** генерация PK (`acc_`,`vid_`,`CASE-2026-`) под `pg_advisory_xact_lock(hashtext(prefix))` — сериализация во избежание дублей PK; лок снимается на commit [ФАКТ].
- **`_manual_source`/`_upload_source`:** ленивое создание синтетических источников `src_manual`/`src_upload` (`Source`, `models.py:192`).
- **`_resolve_account` (media) / inline-resolve (manual):** единая логика выбора аккаунта (по id → по username с созданием → fallback `acc_upload`/`acc_manual`).
- **`_build_post_body`/`_to_int`/`_parse_csv` (batch):** нормализация сырого ввода в `PostBody`.
- **`qrdecode.decode` / `phash.phash` / `phash.hamming`:** локальные провайдеры распознавания QR и перцептивного хеша, оба gated и graceful.
- **`vision.analyze_image` / `transcribe_audio` / `mode` / `available`:** OpenAI Vision/Whisper, gated на `OPENAI_API_KEY`+`openai`, с записью в реестр capabilities (`record`).
- **`collectors.__init__.create_video_case` (`collectors/__init__.py:119`):** не эндпоинт домена, но эталон того же конвейера для автоматического сбора; ручные пути сознательно его дублируют (одинаковые шаги Video→analyze→assess→Case→NER→ActivityEvent), что подтверждает заявленную в комментариях единость конвейера ([ФАКТ] `manual.py:3-5`, `batch.py:5-6`, `media.py:3-8`).

**Общие наблюдения по домену:**
- Все четыре пути синхронны: Celery **не используется** ни в одном эндпоинте — тяжёлые OpenAI-вызовы выполняются внутри HTTP-запроса [ФАКТ].
- Нет дедупликации контента ни в одном пути (повторный ввод создаёт новые кейсы); phash в `media/upload` лишь сохраняется для последующего анализа, но не блокирует загрузку [ФАКТ].
- `media/upload` всегда отдаёт HTTP 200 (catch-all), а `manual/batch` — тоже всегда 200 с `status` внутри; только `manual/account` и `manual/post` бросают `HTTPException(400)`/422 [ФАКТ].


---

## Домен: Кейсы, расследования, рабочий процесс, отчёты

Этот домен охватывает жизненный цикл финансово-разведывательного дела (Case): ленту/поиск кейсов, детальную карточку, триаж-очередь, канбан-доску, аналитический вердикт, управляемый рабочий процесс (workflow с действиями), комментарии, журнал активности (audit), генерацию PDF-отчёта и экспорт единого ZIP-архива.

**Общие факты привязки (важно для всех функционалов):**
- Все маршруты домена монтируются с префиксом `/api` [ФАКТ] `backend/app/main.py:244` (для `cases/comments/reports/review`) и `:250` (для `export_bundle`, `workflow` через `_PRODUCTION_ROUTERS`).
- Ни один endpoint домена НЕ объявляет зависимости, кроме `Depends(get_db)` — нет `Depends(require_role)` (grep по cases/review/workflow/comments/reports/export_bundle вернул пусто) [ФАКТ]. Значит, при `AUTH_ENABLED=true` доступ ограничивается лишь глобальным middleware (если есть), а при `AUTH_ENABLED=false` (дефолт) запросы выполняются как синтетический admin [ФАКТ] `backend/app/security/auth.py:35-41`, `backend/app/security/__init__.py:24`. Роли системы: `("admin","analyst","viewer")` [ФАКТ] `auth.py:31`.
- Модель `Case` хранит и аналитические данные, и поля воркфлоу: `status` (default `open`), `analyst_verdict` (default `unreviewed`), `assignee`, `review_notes`, `reviewed_at`, `priority`, `severity`, риск-разбивка по 5 каналам, JSON-поля (`timeline`, `indicators` и т.д.) [ФАКТ] `backend/app/models.py:97-147`.
- `ActivityEvent` — общий audit-лог: `kind` (ingest/review/case/system/alert), `actor`, `case_id`, `message`, `meta` (JSON) [ФАКТ] `models.py:209-218`.
- `Comment` — нити обсуждения: `case_id`, `author`, `body`, `created_at` [ФАКТ] `models.py:250-257`.

---

## 1. GET /cases — Лента расследований (список с фильтрами/поиском/пагинацией)

### Общая информация
- **Название:** Список кейсов / лента расследований.
- **Назначение:** Постраничный, фильтруемый и сортируемый перечень дел, ранжированных по риску.
- **Для кого:** Аналитик, ведущий аналитик, admin (в dev — все). Также используется как источник данных для канбан-доски.
- **Где расположен:** Endpoint `GET /api/cases` [ФАКТ] `backend/app/routers/cases.py:73-138`; Frontend `frontend/app/investigations/page.tsx` и косвенно `frontend/app/board/page.tsx:81`.

### Бизнес-логика
Решает задачу триажа потока автоматически созданных дел: аналитик находит приоритетные кейсы по риску/категории/платформе/статусу/тексту. Поддерживает процессы «обзор очереди по риску», «фильтрация по статусу для канбана», «поиск по сущности/автору/ID».

### Пошаговый сценарий
1. Пользователь открывает `/investigations`. Frontend строит query из state: `q, category, platform, status, min_risk, sort, page, page_size=20` [ФАКТ] `investigations/page.tsx:47-58`; поиск дебаунсится 300мс `:38-41`; смена любого фильтра сбрасывает `page=1` `:43`.
2. Параллельно грузится `GET /cases/facets` для наполнения выпадающих списков `:45`.
3. Backend: базовый join `Case ⨝ Video` `cases.py:88`; фильтр по диапазону риска `min_risk..max_risk` (дефолт 0..100) `:89`; опциональные фильтры `category/status/priority` (на Case) и `platform` (на Video) `:90-97`.
4. При `q` — `ILIKE %q%` по `Case.id`, `Video.title`, плюс подзапросы: case_ids через `CaseEntity⨝Entity.value` и video_ids через `Video⨝Account.username` `:99-120`.
5. Сортировка по whitelisted-колонке (`risk_score/created_at/confidence/views`, иначе fallback на `risk_score`) и направлению `order` `:122-128`.
6. `total = query.count()`, затем offset/limit `:130-131`.
7. Брифы строятся через `_briefs()` — 2 запроса (videos + accounts), без N+1 `:46-70`.
8. Ответ рендерится таблицей; чекбоксы позволяют bulk-операции (см. п.8 — bulk-review).

### Техническая реализация
- **API:** `GET /api/cases` с query-параметрами (все Query, без Pydantic-body).
- **Структура ответа:** `{total, page, page_size, items:[{id, video_id, risk_score, confidence, category, status, priority, severity, created_at, platform, views, title, author}]}` [ФАКТ] `cases.py:62-70,133-138`.
- **Валидации:** типизация FastAPI Query (`min_risk:float`, `page:int` и т.д.); явных границ нет (`page_size` не ограничен сверху) [ПРЕДПОЛОЖЕНИЕ: риск тяжёлого запроса при больших page_size].
- **БД:** `cases`, `videos`, `accounts`, `case_entities`, `entities`.
- **Очереди/интеграции:** нет.

### Sequence Diagram
Пользователь → Investigations UI → Frontend(useApi query) → GET /api/cases → SQLAlchemy(join+filter+count+page) → Postgres → JSON {total,items} → таблица кейсов.

### Состояния
- Начальное: дефолтные фильтры (риск 0-100, sort=risk_score desc, page=1).
- Промежуточные: применённые фильтры/поиск/страница.
- Конечное: страница результатов (или пусто).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Пустой список | Нет совпадений | `items:[]`, UI EmptyState `investigations:254-256` | Ослабить фильтры |
| 422 | Нечисловой `min_risk`/`page` | FastAPI validation error | Корректный тип |
| 500 | Сбой БД | Stacktrace/500 | Проверить БД |
| Медленный ответ | Большой `page_size`, ILIKE по тексту | Деградация latency | [ПРЕДПОЛОЖЕНИЕ] лимит page_size |

### Права доступа
В dev (`AUTH_ENABLED=false`) — открыт всем как admin [ФАКТ]. Guard роли отсутствует, любой аутентифицированный (включая `viewer`) видит ленту [ФАКТ — нет require_role].

### Edge Cases
- Пустая БД → `total:0`. 
- `q` по несуществующей сущности → пусто. 
- Кейс без Video (битый FK) → `_briefs` подставляет `""/0` `:67-68`. 
- Дубликаты: невозможны (PK на id). 
- Конкурентность: чтение неблокирующее. 
- Capability-gating: нет внешних ключей, всегда работает.

### Пример
`GET /api/cases?q=t.me/InvestPro&min_risk=70&sort=risk_score&page=1&page_size=20` → `{total:3, items:[{id:"CASE-1042", risk_score:91, category:"Investment Fraud", status:"open", platform:"TikTok", author:"invest_pro_kz", title:"Гарантированный доход 300%"}, ...]}`.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| Фильтр | Вводит запрос/риск | query+count+page | Список |
| Сортировка | Клик по колонке | order_by | Пересортировка |
| Пагинация | Назад/Вперёд | offset/limit | Новая страница |

---

## 2. GET /cases/facets — Справочник значений фильтров

### Общая информация
- **Назначение:** Distinct-значения для выпадающих списков фильтров.
- **Для кого:** Frontend ленты (служебный).
- **Где:** `GET /api/cases/facets` [ФАКТ] `cases.py:141-152`; потребитель `investigations/page.tsx:45`.

### Бизнес-логика
Динамически наполняет фильтры реально присутствующими в БД категориями/платформами/статусами/приоритетами — без хардкода.

### Пошаговый сценарий
1. UI монтируется → `useApi("/cases/facets")`.
2. Backend выполняет 4 `distinct()`-запроса: `Case.category`, `Video.platform`, `Case.status`, `Case.priority`, отфильтровывая пустые и сортируя `cases.py:143-152`.
3. Frontend рендерит `<option>` в селекты `:130-157`.

### Техническая реализация
- **API:** `GET /api/cases/facets`.
- **Ответ:** `{categories:[], platforms:[], statuses:[], priorities:[]}` (отсортированы) [ФАКТ] `:147-152`.
- **БД:** `cases`, `videos`. Интеграций нет.

### Sequence Diagram
UI → GET /api/cases/facets → 4×distinct → Postgres → JSON списков → селекты.

### Состояния
Начальное — пустые селекты; конечное — заполненные. Промежуточных нет.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Пустые массивы | Пустая БД | Только «Все» | Загрузить данные |
| 500 | Сбой БД | 500 | Проверить БД |

### Права доступа
Открыт (dev=admin), guard роли нет [ФАКТ].

### Edge Cases
Пустая БД → пустые списки; NULL-значения исключаются (`if r[0]`). Capability-gating неприменим.

### Пример
`{"categories":["Crypto Scam","Investment Fraud"],"platforms":["TikTok","YouTube"],"statuses":["closed","open"],"priorities":["high","medium"]}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Загрузка фильтров | Открыл ленту | 4 distinct | Наполнены селекты |

---

## 3. GET /cases/export.csv — Экспорт всех кейсов в CSV

### Общая информация
- **Назначение:** Выгрузка всех кейсов в CSV для офлайн-анализа/отчётности.
- **Для кого:** Аналитик/руководитель.
- **Где:** `GET /api/cases/export.csv` [ФАКТ] `cases.py:155-177`; UI-кнопка «Экспорт CSV» через `exportCsvUrl()` `investigations/page.tsx:84-89`.

### Бизнес-логика
Полная выгрузка реестра дел (все строки, без фильтров) с ключевыми полями + геолокацией и вердиктом аналитика.

### Пошаговый сценарий
1. Пользователь жмёт «Экспорт CSV» (обычная ссылка `<a href>`).
2. Backend выбирает ВСЕ кейсы, сорт по `risk_score desc` `:157`.
3. Пишет заголовок и строки; для каждого кейса дозапрашивает Video и Account (N+1!) `:165-172` [ФАКТ — потенциальная неэффективность].
4. Возвращает `StreamingResponse text/csv` с `Content-Disposition: attachment` `:174-177`.

### Техническая реализация
- **API:** `GET /api/cases/export.csv`. Тела нет.
- **Колонки:** case_id, risk_score, confidence, category, severity, priority, status, analyst_verdict, platform, views, author, city, country, created_at [ФАКТ] `:160-164`.
- **БД:** `cases`,`videos`,`accounts`. Очередей/интеграций нет. Формируется синхронно в памяти (`io.StringIO`).

### Sequence Diagram
Пользователь → клик ссылки → GET /api/cases/export.csv → select all + per-row Video/Account → CSV в StringIO → StreamingResponse(attachment) → скачивание файла.

### Состояния
Начальное — запрос; конечное — отдан файл `ai-media-watch-cases.csv`.

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| Тайм-аут/память | Очень много кейсов (N+1, всё в памяти) | Медленно/OOM | — | [ПРЕДПОЛОЖЕНИЕ] потоковая генерация/limit |
| Битый FK видео | Video None | пустые поля | 200 | — |
| 500 | Сбой БД | 500 | 500 | Проверить БД |

### Права доступа
Открыт (dev=admin). Guard нет — `viewer` тоже может экспортировать [ФАКТ].

### Edge Cases
Пустая БД → CSV из одного заголовка. Конкурентность — снимок на момент запроса. Capability-gating неприменим (нет внешних ключей).

### Пример
Скачивается файл: `CASE-1042,91,88,Investment Fraud,critical,high,open,confirmed,TikTok,840000,invest_pro_kz,Алматы,KZ,2026-06-15T...`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Экспорт | Клик «Экспорт CSV» | select all → CSV | Файл .csv |

---

## 4. GET /cases/{id} — Детальная карточка кейса

### Общая информация
- **Назначение:** Полное «досье» по делу: риск-разбивка, доказательства (timeline/OCR/объекты/субтитры/аудио), сущности, связанные дела, видео/аккаунт/кампания, статус вердикта.
- **Для кого:** Аналитик (основной экран расследования).
- **Где:** `GET /api/cases/{case_id}` [ФАКТ] `cases.py:180-278`; UI `frontend/app/cases/[id]/page.tsx:186`.

### Бизнес-логика
Центральный экран расследования; агрегирует все данные кейса в один ответ. На его основе вызываются десятки доп-эндпоинтов (manipulation, damage, explain, duplicates, license-check, similar, forecast, comments, activity, workflow) — см. `cases/[id]/page.tsx:186-201`.

### Пошаговый сценарий
1. Пользователь переходит по `/cases/CASE-1042`.
2. Backend: `db.get(Case)` → 404 если нет `:182-184`; затем Video, Account, Campaign (если есть) `:185-187`.
3. Сущности: `CaseEntity ⨝ Entity` с `timestamp_seconds` `:189-201`.
4. Связанные дела: `CaseRelation ⨝ Case` по убыванию similarity `:203-222`.
5. Возвращается крупный объект со всеми полями кейса + вложенные `video`, `account`, `entities`, `related_cases`, `transcript` из видео `:224-278`.
6. Frontend параллельно тянет activity, comments, manipulation, damage, explain, duplicates, license, similar, forecast `:187-201`; рендерит workflow-блок `InvestigationWorkflow` `:411`; кнопки отчёта/ZIP/графа `:398-407`.

### Техническая реализация
- **API:** `GET /api/cases/{case_id}`.
- **Ответ:** см. `cases.py:224-278` (id, risk_score, confidence, category, status, priority, severity, summary, verdict, risk_speech/ocr/visual/metadata/network, timeline, ocr_evidence, detected_objects, risk_factors, recommendations, subtitles, audio_markers, indicators, assignee, analyst_verdict, review_notes, reviewed_at, city/country/lat/long, created/updated, transcript, campaign_id/name, video{}, account{}, entities[], related_cases[]).
- **Валидация:** 404 при отсутствии.
- **БД:** `cases, videos, accounts, campaigns, case_entities, entities, case_relations`. Интеграций/очередей нет.

### Sequence Diagram
Пользователь → Case UI → GET /api/cases/{id} → get(Case)→[404] → get Video/Account/Campaign + entities + relations → Postgres → JSON-досье → рендер карточки + сабзапросы (activity/workflow/...).

### Состояния
Начальное — загрузка (CaseSkeleton); конечное — карточка; альтернативное — ErrorState/404.

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| Case not found | Нет кейса | HTTPException | 404 | Верный id |
| Битый FK video | Video None → `video:null` | UI без видео-блоков | 200 | Чинить данные |
| ErrorState | Сбой сети/500 | UI `ErrorState` `[id]:306` | — | Повтор |

### Права доступа
Открыт (dev=admin). Просмотр доступен всем ролям (нет guard) [ФАКТ].

### Edge Cases
Кейс без видео → `video/account=null`, transcript=`""`. Нет сущностей → `entities:[]`, UI «Сущности не извлечены» `[id]:1203-1204`. Нет связанных → `related_cases:[]`. Capability-gating неприменим к самому эндпоинту (детерминирован), но дочерние блоки (summary/translate/forecast) деградируют на fallback при отсутствии OpenAI-ключа.

### Пример
`GET /api/cases/CASE-1042` → объект с `risk_score:91`, `analyst_verdict:"unreviewed"`, `entities:[{type:"telegram",value:"t.me/InvestPro",risk:88}]`, `related_cases:[{case_id:"CASE-0998",similarity:0.82,reason:"тот же кошелёк"}]`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Открытие | Клик по ID | get Case + связи | Полное досье |
| Дочерние блоки | Авто | 9+ параллельных запросов | Карточки разведданных |

---

## 5. PATCH /cases/{id}/status — Смена статуса (канбан-доска)

### Общая информация
- **Назначение:** Прямое изменение `status` кейса (open/in_review/escalated/closed).
- **Для кого:** Аналитик на канбан-доске.
- **Где:** `PATCH /api/cases/{case_id}/status` [ФАКТ] `cases.py:281-288`; UI `frontend/app/board/page.tsx:43-53,100-110`.

### Бизнес-логика
Перемещение дела между этапами процесса (Открыт → На проверке → Эскалирован → Закрыт). Канбан вызывает кнопками «←/→».

### Пошаговый сценарий
1. На `/board` загружаются 4 колонки по `GET /cases?status=...&page_size=50` `board:79-83`.
2. Пользователь жмёт стрелку → `patchStatus(id, to)` → `PATCH /api/cases/{id}/status?status=<value>` (статус — query-параметр!) `board:43-53`.
3. Backend: `get(Case)` → 404; присваивает `case.status=status`, commit `cases.py:282-288`.
4. UI перезагружает доску `board:104`.

### Техническая реализация
- **API:** `PATCH /api/cases/{case_id}/status` — параметр `status:str` как **query** (не body) [ФАКТ] `cases.py:282`, подтверждено фронтом `board:46`.
- **Ответ:** `{id, status}`.
- **Валидация:** значение `status` НЕ валидируется по enum (любая строка принимается) [ФАКТ — нет проверки].
- **Audit:** ActivityEvent НЕ пишется (в отличие от review) [ФАКТ — отсутствует].
- **БД:** `cases`. Очередей/интеграций нет.

### Sequence Diagram
Пользователь → Board → fetch PATCH /cases/{id}/status?status=closed → get(Case)→[404] → set status + commit → Postgres → {id,status} → reload доски.

### Состояния
Начальное — текущий статус; конечное — новый статус. Промежуточный — `busy` (спиннер) `board:193`.

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| Case not found | Нет кейса | HTTPException | 404 | Верный id |
| Невалидный статус | Произвольная строка | Принимается без проверки | 200 | [ПРЕДПОЛОЖЕНИЕ] добавить enum-валидацию |
| PATCH failed | non-OK ответ | `throw` → ErrorState `board:52,105` | — | Повтор |

### Права доступа
Открыт (dev=admin). Guard нет — `viewer` технически может менять статус [ФАКТ].

### Edge Cases
Нет audit-следа изменения статуса (рассинхрон с философией review). Конкурентность: «последняя запись побеждает», без оптимистичной блокировки. Произвольный статус сломает фильтр доски (кейс «исчезнет» из 4 колонок). Capability-gating неприменим.

### Пример
`PATCH /api/cases/CASE-1042/status?status=closed` → `{"id":"CASE-1042","status":"closed"}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Перемещение | Стрелка на доске | set status+commit | Карточка в новой колонке |

---

## 6. GET /queue — Очередь триажа по вердикту

### Общая информация
- **Назначение:** Приоритизированная очередь дел для проверки, сгруппированная по вердикту аналитика.
- **Для кого:** Аналитик/ведущий аналитик.
- **Где:** `GET /api/queue` [ФАКТ] `backend/app/routers/review.py:46-58`; UI `frontend/app/queue/page.tsx:29-31`.

### Бизнес-логика
Рабочий список «что проверить»: по умолчанию `unreviewed`, отсортирован по риску; счётчики по всем вердиктам для вкладок.

### Пошаговый сценарий
1. Пользователь открывает `/queue`, вкладка `unreviewed` (или confirmed/escalated/dismissed/all) `queue:19-31`.
2. `GET /queue?verdict=<tab>&limit=80`.
3. Backend фильтрует `Case.analyst_verdict==verdict` (кроме `all`), сорт по риску, `limit` `review.py:48-51`.
4. Считает counts по 4 вердиктам и total `:53-57`.
5. Карточки строятся `_queue_card()` (per-card Video+Account — N+1) `:32-43`; первые 3 индикатора `:42`.
6. UI рендерит карточки с inline-кнопками review (см. п.7).

### Техническая реализация
- **API:** `GET /api/queue?verdict=unreviewed&limit=60`.
- **Ответ:** `{items:[card], counts:{unreviewed,confirmed,dismissed,escalated}, total}` [ФАКТ] `:54-58`.
- **card:** id, risk_score, confidence, category, severity, priority, status, analyst_verdict, assignee, title, platform, views, author, created_at, indicators[≤3] `:35-43`.
- **БД:** `cases, videos, accounts`. Очередей/интеграций нет.

### Sequence Diagram
Пользователь → Queue UI → GET /api/queue?verdict=...&limit → filter+order+limit + counts(4) → Postgres → {items,counts,total} → карточки.

### Состояния
Начальное — вкладка unreviewed; промежуточное — переключение вкладок; конечное — список карточек/пусто.

### Ошибки
| Ошибка | Причина | Реакция | HTTP |
|---|---|---|---|
| Пустая очередь | Нет дел в состоянии | EmptyState `queue:74-76` | 200 |
| 500 | Сбой БД | ErrorState | 500 |

### Права доступа
Открыт (dev=admin). Guard нет [ФАКТ].

### Edge Cases
`verdict` вне множества (но не `all`) → пустой список (нет валидации значения). Очень большой `limit` — не ограничен. Capability-gating неприменим.

### Пример
`GET /api/queue?verdict=unreviewed&limit=80` → `{items:[{id:"CASE-1042",risk_score:91,indicators:["Обещание гарантированного дохода"]}], counts:{unreviewed:42,confirmed:10,dismissed:8,escalated:5}, total:65}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Вкладка | Выбор вердикта | filter+counts | Очередь |
| Inline-review | Кнопки на карточке | см. п.7 | Карточка уходит |

---

## 7. POST /cases/{id}/review — Вердикт аналитика по делу

### Общая информация
- **Назначение:** Установка вердикта (unreviewed/confirmed/dismissed/escalated), заметок, исполнителя; авто-смена статуса; запись в audit.
- **Для кого:** Аналитик.
- **Где:** `POST /api/cases/{case_id}/review` [ФАКТ] `review.py:61-89`; UI: карточка кейса `cases/[id]/page.tsx:294-303`, очередь `queue:34-42`.

### Бизнес-логика
Ключевое решение расследования. Вердикт детерминированно отображается в статус: `confirmed→open`, `dismissed→closed`, `escalated→escalated` (`STATUS_FOR` `review.py:17`). Каждое действие логируется.

### Пошаговый сценарий
1. Аналитик жмёт «Подтвердить/Эскалировать/Отклонить» (карточка `review(v)` `[id]:294`, либо очередь).
2. `POST /cases/{id}/review` с `{verdict, notes?, assignee?}`.
3. Backend валидирует `verdict ∈ VERDICTS` → 400 иначе `:63-64`; `get(Case)` → 404 `:65-67`.
4. Сохраняет prev, ставит `analyst_verdict`, опц. `review_notes`, `assignee` `:69-74`.
5. Если verdict ≠ unreviewed → `reviewed_at=utcnow()` и `status=STATUS_FOR[verdict]` `:75-77`.
6. Пишет `ActivityEvent(kind="review", message="Вердикт: prev → new")` `:79-83`, commit.
7. UI: `reload()` карточки + `reloadActivity()`; в очереди карточка покидает вкладку unreviewed.

### Техническая реализация
- **API:** `POST /api/cases/{case_id}/review`.
- **Body (Pydantic `ReviewBody`):** `verdict:str, notes:str|None, assignee:str|None` [ФАКТ] `:20-24`.
- **Ответ:** `{id, analyst_verdict, status, assignee, review_notes, reviewed_at}` `:85-89`.
- **Бизнес-правила:** VERDICTS=`["unreviewed","confirmed","dismissed","escalated"]` `:15`; STATUS_FOR `:17`.
- **БД:** `cases` (update), `activity_events` (insert). Очередей/интеграций нет.

### Sequence Diagram
Пользователь → кнопка вердикта → POST /cases/{id}/review {verdict} → [400 если verdict невалиден] → get(Case)[404] → set verdict/status/reviewed_at → insert ActivityEvent → commit → JSON → reload UI.

### Состояния
Начальное — `unreviewed`/`open`; конечное — `confirmed`→open / `dismissed`→closed / `escalated`→escalated, `reviewed_at` установлен.

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| Невалидный verdict | Не из VERDICTS | HTTPException | 400 | Допустимое значение |
| Case not found | Нет кейса | HTTPException | 404 | Верный id |
| 500 | Сбой БД | rollback/500 | 500 | Повтор |

### Права доступа
Открыт (dev=admin). Guard роли нет — теоретически `viewer` может выносить вердикт [ФАКТ; ПРЕДПОЛОЖЕНИЕ: в проде требуется analyst+]. Поле actor берётся из `assignee` тела (UI шлёт "Lead Analyst"/"Ведущий аналитик"), не из токена [ФАКТ] `:80`.

### Edge Cases
`notes=None`/`assignee=None` → поля не трогаются. `verdict="unreviewed"` → reviewed_at/status НЕ меняются (возврат в очередь). Конкурентность: два аналитика — последний побеждает, оба события в audit. Capability-gating неприменим.

### Пример
`POST /cases/CASE-1042/review {"verdict":"confirmed","notes":"Кошелёк в чёрном списке","assignee":"Lead Analyst"}` → `{"id":"CASE-1042","analyst_verdict":"confirmed","status":"open","assignee":"Lead Analyst","review_notes":"Кошелёк в чёрном списке","reviewed_at":"2026-06-18T..."}` + ActivityEvent «Вердикт: unreviewed → confirmed: Кошелёк в чёрном списке».

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Вердикт | Клик «Подтвердить» | set verdict+status+audit | Кейс открыт/проверен |

---

## 8. POST /cases/bulk-review — Массовый вердикт

### Общая информация
- **Назначение:** Применить один вердикт к набору кейсов разом.
- **Для кого:** Аналитик (массовый триаж в ленте).
- **Где:** `POST /api/cases/bulk-review` [ФАКТ] `review.py:92-116`; UI bulk-панель `investigations/page.tsx:71-75,100-108`.

### Бизнес-логика
Ускоряет обработку очереди: выделил чекбоксами несколько дел → «Подтвердить/Эскалировать/Отклонить» одним кликом.

### Пошаговый сценарий
1. В ленте пользователь отмечает чекбоксы (`selected` Set) `investigations:63-70`.
2. Жмёт bulk-кнопку → `apiPost("/cases/bulk-review",{case_ids, verdict})` `:71-75`.
3. Backend валидирует verdict `:94-95`; цикл по `case_ids`: пропуск отсутствующих `:99-102`; ставит вердикт/assignee, при ≠unreviewed — reviewed_at+status `:103-108`; на каждый кейс — ActivityEvent (`bulk:True`) `:109-113`.
4. Один commit `:115`; ответ `{updated, verdict}`.
5. UI очищает выбор и reload `:73-74`.

### Техническая реализация
- **API:** `POST /api/cases/bulk-review`.
- **Body (`BulkReviewBody`):** `case_ids:list[str], verdict:str, assignee:str|None="Lead Analyst"` [ФАКТ] `:26-29`.
- **Ответ:** `{updated:int, verdict:str}` `:116`.
- **БД:** `cases` (multi-update), `activity_events` (multi-insert). Очередей/интеграций нет.

### Sequence Diagram
Пользователь → bulk-панель → POST /cases/bulk-review {ids,verdict} → [400 если verdict невалиден] → for id: get/skip → set verdict+status+audit → commit → {updated} → очистка выбора+reload.

### Состояния
Начальное — N выбранных unreviewed; конечное — все существующие получили вердикт; отсутствующие — пропущены (не считаются в updated).

### Ошибки
| Ошибка | Причина | Реакция | HTTP |
|---|---|---|---|
| Невалидный verdict | Не из VERDICTS | HTTPException | 400 |
| Несуществующий id | Нет кейса | `continue` (тихий пропуск) | 200 |
| 500 | Сбой БД | rollback всей пачки | 500 |

### Права доступа
Открыт (dev=admin). Guard нет [ФАКТ]. actor=`assignee` тела (дефолт "Lead Analyst").

### Edge Cases
Пустой `case_ids` → `updated:0`. Часть id невалидна → молча пропускаются (UI не узнаёт). Дубликаты в списке → обработаются дважды (несколько событий). Транзакционность — вся пачка в одном commit. Capability-gating неприменим.

### Пример
`POST /cases/bulk-review {"case_ids":["CASE-1042","CASE-0999","CASE-XXXX"],"verdict":"dismissed"}` → `{"updated":2,"verdict":"dismissed"}` (третий не найден), 2 кейса → status `closed`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Выбор | Чекбоксы | сбор Set | N выбрано |
| Массовый вердикт | Кнопка | loop+commit | N обновлено |

---

## 9. GET /cases/{id}/activity — Журнал активности кейса

### Общая информация
- **Назначение:** Хронология действий по делу (review/case/ingest и т.д.).
- **Для кого:** Аналитик (audit-трейл).
- **Где:** `GET /api/cases/{case_id}/activity` [ФАКТ] `review.py:119-133`; UI блок «Активность» `cases/[id]/page.tsx:187,1005-1025`.

### Бизнес-логика
Прозрачность и аудит: кто и что делал (вердикт, комментарий, добавление в watchlist, формирование отчёта, закрытие).

### Пошаговый сценарий
1. Карточка монтируется → `useApi("/cases/{id}/activity")`.
2. Backend: `ActivityEvent.case_id==id`, сорт `created_at desc` `:121-126`.
3. Ответ — список `{id,kind,actor,message,created_at}`.
4. UI показывает первые 6 событий с цветовым кодом по kind `[id]:1011-1022`.

### Техническая реализация
- **API:** `GET /api/cases/{case_id}/activity`.
- **Ответ:** `{items:[{id,kind,actor,message,created_at}]}` [ФАКТ] `:127-133`.
- **БД:** `activity_events` (read). Источники записей: review/bulk-review (`review.py`), workflow `do_action` (`workflow.py:185,200,218,223,230,235`), comments (`comments.py:42`). Интеграций нет.

### Sequence Diagram
UI → GET /cases/{id}/activity → query ActivityEvent desc → Postgres → {items} → таймлайн.

### Состояния
Начальное — пусто/загрузка; конечное — список событий (или скрыт, если `items.length==0` `[id]:1005`).

### Ошибки
| Ошибка | Причина | Реакция | HTTP |
|---|---|---|---|
| Пусто | Нет событий | Блок скрыт | 200 |
| 500 | Сбой БД | 500 | 500 |

### Права доступа
Открыт (dev=admin). Guard нет [ФАКТ]. Примечание: `PATCH /status` не создаёт событий — пробел в аудите [ФАКТ].

### Edge Cases
Нет событий → `items:[]`. Несуществующий case_id → пустой список (без 404 — фильтр просто не находит). Capability-gating неприменим.

### Пример
`{"items":[{"id":12,"kind":"review","actor":"Lead Analyst","message":"Вердикт: unreviewed → confirmed","created_at":"2026-06-18T..."}]}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Просмотр | Открыл кейс | query audit | Таймлайн действий |

---

## 10. GET /cases/{id}/workflow — Состояние управляемого рабочего процесса

### Общая информация
- **Назначение:** Вычисляемое из данных кейса состояние расследования: стадия, прогресс, чек-лист, приоритетные действия.
- **Для кого:** Аналитик (направляющий «мастер» расследования).
- **Где:** `GET /api/cases/{case_id}/workflow` [ФАКТ] `backend/app/routers/workflow.py:154-159`; UI `frontend/components/investigation-workflow.tsx:31`.

### Бизнес-логика
Без отдельной таблицы: состояние **выводится** из существующих полей кейса (статус, вердикт, сущности, кампания, watchlist) `workflow.py:1-6`. Ведёт аналитика по этапам: Триаж → Расследование → Решение/действие → Закрыт `:137`.

### Пошаговый сценарий
1. На карточке монтируется `InvestigationWorkflow` → `GET /cases/{id}/workflow`.
2. Backend `_ctx()` собирает case/video/account/entities `:37-47`; 404 если нет кейса `:157-158`.
3. `_stage()` определяет стадию по status/verdict `:50-59`.
4. `_build_workflow()` строит чек-лист из 9 пунктов (evidence, entities, watchlist, duplicates, network, license, verdict, action, resolved) с флагами done/optional/action/link `:73-111`; проверяет покрытие watchlist по терминам `:65-69`, привязку к кампании `case_campaign()` `:147-151`.
5. Прогресс = доля выполненных НЕопциональных пунктов `:113-115`.
6. `next_actions` (≤5) зависят от стадии: до вердикта — confirm/escalate/dismiss; после — watchlist/monitor/report/complaint/resolve `:117-143`.
7. UI рендерит степпер стадий, прогресс-бар, чек-лист и кнопки действий `investigation-workflow.tsx:58-149`.

### Техническая реализация
- **API:** `GET /api/cases/{case_id}/workflow`.
- **Ответ:** `{case_id, stage, stages[4], progress, verdict, status, risk_score, checklist[], next_actions[≤5]}` [ФАКТ] `:134-144`.
- **Бизнес-константы:** `GAMBLING_INVEST={Illegal Gambling, Investment Fraud, Pyramid Scheme, Crypto Scam}` `:32` — влияет на пункты «license» и «жалоба регулятору».
- **БД:** `cases, videos, accounts, entities, case_entities, watchlists, campaigns`. Очередей нет; внешних интеграций нет (чистый вывод состояния).

### Sequence Diagram
UI(InvestigationWorkflow) → GET /cases/{id}/workflow → _ctx(case+ents) [404] → _stage + _build_workflow(checklist/progress/next_actions) → Postgres(reads) → JSON состояния → степпер+чек-лист+кнопки.

### Состояния
- Начальное: «Триаж» (unreviewed, open).
- Промежуточные: «Расследование» (status=in_review), «Решение / действие» (verdict confirmed/escalated).
- Конечное: «Закрыт» (status=closed или verdict=dismissed) `:50-59`.

### Ошибки
| Ошибка | Причина | Реакция | HTTP |
|---|---|---|---|
| Кейс не найден | Нет кейса | HTTPException «Кейс не найден» | 404 |
| 500 | Сбой БД | 500 | 500 |

### Права доступа
Открыт (dev=admin). Guard нет [ФАКТ].

### Edge Cases
Нет сущностей → пункты watchlist/entities выставляются done=true/false соответствующе (`done: watchlisted or not ents` `:82`) — спорная логика, но детерминирована. Категория не из GAMBLING_INVEST → пункт «license» помечается done+optional `:95-96`. Пункт «duplicates» всегда `done:False, optional:True` `:86-87`. Capability-gating: модуль чисто детерминирован, ключей не требует.

### Пример
unreviewed-кейс Investment Fraud с 2 сущностями (не в watchlist): `{stage:"Триаж", progress:33, checklist:[...evidence done, entities done, watchlist not-done(action:watchlist_entities), ...verdict not-done(action:verdict)], next_actions:[{label:"Подтвердить угрозу",action:"confirm"},{label:"Эскалировать",action:"escalate"},{label:"Отклонить",action:"dismiss"}]}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Загрузка | Открыл кейс | вывод состояния | Степпер+чек-лист |
| Прогресс | — | done/core | % завершения |

---

## 11. POST /cases/{id}/action — Выполнение действия рабочего процесса

### Общая информация
- **Назначение:** Реальное выполнение действия процесса (вердикт, watchlist, мониторинг, отчёт, жалоба, закрытие) с записью в audit и возвратом нового состояния workflow.
- **Для кого:** Аналитик.
- **Где:** `POST /api/cases/{case_id}/action` [ФАКТ] `workflow.py:167-242`; UI `investigation-workflow.tsx:35-52`.

### Бизнес-логика
Единая точка действий «мастера»: меняет данные кейса и связанные сущности, возвращая обновлённый `workflow` (UI сразу перерисовывается без доп-запроса).

### Пошаговый сценарий (по action)
1. UI `act(action)` → `POST /cases/{id}/action {action}` `:39`. Доп. логика: для `report` открывается PDF-окно `:40-41`; для `complaint_*` дополнительно вызывается `/complaint` `:42-46`.
2. Backend `_ctx()` + 404 `:169-171`. Ветвление по `a`:
   - **confirm/escalate/dismiss** → verdict+reviewed_at+status (`confirmed→open, escalated→escalated, dismissed→closed`), assignee если пуст, ActivityEvent(review) `:177-186`.
   - **watchlist_entities** → для каждой сущности создаёт `Watchlist` (slug, тип, severity=high, note из кейса), если нет дубля; ActivityEvent(case) `:188-200`.
   - **monitor_entities** → lazy-создание таблицы `EntityMonitor` (`models_ops`), добавление активных мониторов; ошибки гасятся (try/except) `:202-218` [ФАКТ — capability-gating: модуль ops может отсутствовать].
   - **report** → возвращает `url=/api/reports/{id}.pdf`, ActivityEvent `:220-223`.
   - **complaint_platform/regulator** → возвращает `complaint_endpoint` и target, ActivityEvent `:225-230`.
   - **resolve** → `status="closed"`, ActivityEvent(review) `:232-235`.
   - иначе → 400 «Неизвестное действие» `:237-238`.
3. commit; ответ `{status:"ok", message, **extra, workflow:_build_workflow(...)}` `:240-242`.

### Техническая реализация
- **API:** `POST /api/cases/{case_id}/action`.
- **Body (`ActionBody`):** `action:str, actor:str|None="Lead Analyst"` [ФАКТ] `:162-164`.
- **Ответ:** `{status, message, ...extra(url|created|added|complaint_endpoint|target), workflow:{...}}`.
- **БД:** `cases, watchlists, entities, activity_events`, опц. `entity_monitors` (lazy create). Очередей нет.
- **Интеграции:** PDF-генератор (через возвращаемый URL), модуль `models_ops.EntityMonitor` (capability-gated, ошибки логируются и игнорируются `:214-215`).

### Sequence Diagram
Пользователь → кнопка действия → POST /cases/{id}/action {action} → _ctx[404] → ветвь(verdict|watchlist|monitor|report|complaint|resolve|400) → mutate + ActivityEvent → commit → {status,message,extra,workflow} → reload+onChanged.

### Состояния
Зависит от действия: confirm→open, escalate→escalated, dismiss→closed, resolve→closed; watchlist/monitor/report/complaint — состояние кейса не меняют (создают побочные сущности/возвращают URL).

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| Кейс не найден | Нет кейса | HTTPException | 404 | Верный id |
| Неизвестное действие | action вне набора | HTTPException | 400 | Допустимый action |
| monitor сбой | Нет модуля ops/таблицы | warning, added=0, продолжает | 200 | Включить модуль ops |
| 500 | Сбой БД | rollback | 500 | Повтор |

### Права доступа
Открыт (dev=admin). Guard нет [ФАКТ]. actor из тела (по умолчанию "Lead Analyst").

### Edge Cases
`watchlist_entities` при отсутствии сущностей → created=0. Дубли watchlist предотвращаются (проверка по slug и term `:193`). `monitor_entities` деградирует молча при отсутствии `models_ops` (capability-gating) `:204-215`. `report`/`complaint_*` не меняют состояние — только UX-навигация. Конкурентность: повторный confirm идемпотентен по результату, но плодит ActivityEvent.

### Пример
`POST /cases/CASE-1042/action {"action":"watchlist_entities"}` → `{"status":"ok","message":"Добавлено в списки наблюдения: 2 сущностей","created":2,"workflow":{...progress↑, checklist.watchlist.done:true...}}` + 1 ActivityEvent(kind=case).

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Действие | Кнопка «Сущности в наблюдение» | create Watchlist+audit | Watchlist пополнен |
| Вердикт | «Подтвердить угрозу» | verdict+status+audit | Кейс продвинут |
| Закрытие | «Закрыть кейс» | status=closed | Завершён |

---

## 12. GET /cases/{id}/comments и POST /cases/{id}/comments — Комментарии (коллаборация)

### Общая информация
- **Назначение:** Нити обсуждения аналитиков по делу.
- **Для кого:** Аналитики (совместная работа).
- **Где:** `GET|POST /api/cases/{case_id}/comments` [ФАКТ] `backend/app/routers/comments.py:19-45`; UI `cases/[id]/page.tsx:188,286-292`.

### Бизнес-логика
Фиксация рабочих заметок/обсуждений по делу; добавление комментария дополнительно пишет событие в общий audit.

### Пошаговый сценарий
- **GET:** монтируется карточка → `useApi("/cases/{id}/comments")` `[id]:188`; Backend выбирает `Comment.case_id==id`, сорт `created_at asc` `comments.py:20-24`.
- **POST:** пользователь вводит текст и жмёт отправку → `apiPost("/cases/{id}/comments",{body, author:"Lead Analyst"})` `[id]:286-292`; Backend: 404 если кейса нет `:35`; 400 если body пуст `:37-38`; создаёт `Comment` (с trim) `:39`, flush, пишет `ActivityEvent(kind="case", message="Comment added: ...[:80]")` `:42-43`, commit; UI reload comments+activity.

### Техническая реализация
- **API:** `GET /api/cases/{case_id}/comments`; `POST /api/cases/{case_id}/comments`.
- **Body POST (`CommentBody`):** `body:str, author:str="Lead Analyst"` [ФАКТ] `:14-16`.
- **Ответ GET:** `{items:[{id,author,body,created_at}]}`; POST: `{id,author,body,created_at}`.
- **БД:** `comments` (read/insert), `activity_events` (insert при POST). Очередей/интеграций нет.

### Sequence Diagram
Пользователь → поле комментария → POST /cases/{id}/comments {body} → get(Case)[404] → [400 если пусто] → insert Comment + ActivityEvent → commit → JSON → reload веток+активности.

### Состояния
Начальное — список (возможно пустой); конечное — добавлен новый комментарий + событие в audit.

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| Case not found | Нет кейса | HTTPException | 404 | Верный id |
| body required | Пустая/пробельная строка | HTTPException | 400 | Ввести текст |
| 500 | Сбой БД | rollback | 500 | Повтор |

### Права доступа
Открыт (dev=admin). Guard нет — `viewer` тоже может комментировать [ФАКТ]. author не из токена, а из тела [ФАКТ] `:15`.

### Edge Cases
Пустой/пробельный body → 400 (`strip()` `:37`). Очень длинный body — обрезается только в сообщении audit (`[:80]`), сам комментарий сохраняется полностью. Несуществующий кейс на GET → пустой список (без 404, в отличие от POST). Capability-gating неприменим.

### Пример
`POST /cases/CASE-1042/comments {"body":"Сверил кошелёк с реестром — совпадение","author":"Lead Analyst"}` → `{"id":7,"author":"Lead Analyst","body":"Сверил кошелёк...","created_at":"2026-06-18T..."}` + ActivityEvent «Comment added: Сверил кошелёк...».

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Чтение | Открыл кейс | query asc | Лента комментариев |
| Добавление | Отправил текст | insert+audit | Новый коммент |

---

## 13. GET /reports/{id}.pdf — PDF-отчёт о расследовании

### Общая информация
- **Назначение:** Профессиональный PDF-отчёт по делу на русском (брендированный, с разделами и ИИ-выводом).
- **Для кого:** Аналитик/руководитель/для передачи регулятору.
- **Где:** `GET /api/reports/{case_id}.pdf` [ФАКТ] `backend/app/routers/reports.py:261-267`; UI кнопка «Экспорт отчёта» `cases/[id]/page.tsx:398-402`, а также action `report` workflow и переиспользование в bundle.

### Бизнес-логика
Финальный артефакт расследования: единый документ с фактами, риск-разбивкой, доказательствами (timeline/OCR/объекты), сущностями, графом связей, рекомендациями и AI-заключением. Capability-gated: AI-вывод — реальный OpenAI при наличии ключа, иначе детерминированный текст.

### Пошаговый сценарий
1. Пользователь жмёт «Экспорт отчёта» (или action=report в workflow → `window.open(reportUrl)` `investigation-workflow.tsx:40-41`).
2. Backend `build_report_pdf()`: `get(Case)` → 404 `:122-124`; Video, Account, сущности `:125-132`; граф `build_graph(case_id=...)` `:133`; русская сводка `_ru_summary()` `:76-86`.
3. Строит документ ReportLab A4 с баннером, таблицами фактов/риска, timeline (≤8), OCR, объектами, сущностями, графом, рекомендациями `:136-249`.
4. `_ai_conclusion()`: если `openai_llm.available()` и режим "real" — текст модели, иначе детерминированный фолбэк `:89-113` [ФАКТ — capability-gating].
5. Шрифт: DejaVu (кириллица) при наличии, иначе Helvetica `:51-60` [ФАКТ — graceful].
6. Возврат `StreamingResponse application/pdf` (attachment `{id}-otchet.pdf`) `:264-266`.

### Техническая реализация
- **API:** `GET /api/reports/{case_id}.pdf`. Тела нет.
- **Ответ:** бинарный PDF.
- **БД:** `cases, videos, accounts, entities, case_entities` + `build_graph`.
- **Интеграции:** OpenAI (`app.providers.openai_llm`, опционально), ReportLab, DejaVu-шрифты (опционально). Очередей нет — генерация синхронная.

### Sequence Diagram
Пользователь → «Экспорт отчёта» → GET /api/reports/{id}.pdf → build_report_pdf: get(Case)[404] → собрать данные+граф → _ai_conclusion(OpenAI|fallback) → ReportLab build → PDF bytes → StreamingResponse(attachment) → скачивание.

### Состояния
Начальное — запрос; конечное — отдан PDF; ошибочное — 404.

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| Кейс не найден | Нет кейса | HTTPException «Кейс не найден» | 404 | Верный id |
| Нет OpenAI | Ключ отсутствует/ошибка | Фолбэк-текст (warning) | 200 | Задать ключ |
| Нет DejaVu | Шрифт отсутствует | Helvetica (кириллица может пострадать) | 200 | Установить шрифт |
| 500 | Сбой ReportLab/graph | 500 | 500 | Логи |

### Права доступа
Открыт (dev=admin). Guard нет [ФАКТ].

### Edge Cases
Кейс без видео/сущностей/таймлайна → разделы показывают «Не обнаружено»/«Сущности не извлечены» `:215,219,236`. Граф пуст → «0 узлов / 0 связей». OpenAI недоступен → детерминированный вывод (деградация). Конкурентность — отчёт идемпотентен (read-only по данным). Capability-gating: AI и шрифт.

### Пример
`GET /api/reports/CASE-1042.pdf` → PDF «Отчёт о расследовании — CASE-1042», категория «Инвестиционное мошенничество», риск 91/100, таблицы фактов/риска, сущность Telegram, раздел «Вывод ИИ» (OpenAI или фолбэк).

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Экспорт | Клик «Экспорт отчёта» | сбор+ReportLab+AI | Файл -otchet.pdf |

---

## 14. GET /cases/{id}/bundle.zip — Экспорт дела единым ZIP-архивом

### Общая информация
- **Назначение:** Полный пакет материалов по делу одним архивом: PDF-отчёт, JSON данных, JSON графа, текстовые доказательства.
- **Для кого:** Аналитик (передача дела/архивирование/доказательная база).
- **Где:** `GET /api/cases/{case_id}/bundle.zip` [ФАКТ] `backend/app/routers/export_bundle.py:195-263`; UI кнопка «Экспорт ZIP» `cases/[id]/page.tsx:403-407`.

### Бизнес-логика
Единая выгрузка кейса для офлайн-работы/передачи. Принцип «graceful»: любые ошибки возвращают JSON HTTP 200, а не 5xx `export_bundle.py:9`.

### Пошаговый сценарий
1. Пользователь жмёт «Экспорт ZIP» (`<a href="/backend/api/cases/{id}/bundle.zip">`) `[id]:403`.
2. Backend `get(Case)` → если нет, JSON 200 `{status:"error","Кейс не найден"}` `:198-203`.
3. Собирает Video/Account/сущности `:206-213`.
4. `graph.json` через `build_graph` (при ошибке — `{nodes:[],edges:[],error}`) `:216-224`.
5. `case.json` — `_case_dict()` (полные поля Case+video+account+entities+indicators) `:50-134,226`.
6. `evidence.txt` — `_evidence_text()` (таймлайн/OCR/объекты/транскрипт/рекомендации, рус.) `:137-192,227`.
7. `report.pdf` — переиспользует `reports.build_report_pdf` через `_build_report_pdf` (при ошибке кладёт `report.txt`-заглушку) `:37-47,228,232-238`.
8. Пакует ZIP в памяти (`ZIP_DEFLATED`), возвращает `StreamingResponse application/zip` (attachment `{id}-bundle.zip`) `:230-254`.
9. Любая иная ошибка → JSON 200 с текстом `:255-263`.

### Техническая реализация
- **API:** `GET /api/cases/{case_id}/bundle.zip`. Тела нет.
- **Содержимое:** `report.pdf|report.txt`, `case.json`, `graph.json`, `evidence.txt`.
- **БД:** `cases, videos, accounts, entities, case_entities` + `build_graph`.
- **Интеграции:** генератор отчётов (внутренне → OpenAI/ReportLab), `graph_builder`. Очередей нет — синхронно. `_json_default` сериализует datetime `:31-34`.

### Sequence Diagram
Пользователь → «Экспорт ZIP» → GET /api/cases/{id}/bundle.zip → get(Case)[JSON200 если нет] → build_graph(±error) + _case_dict + _evidence_text + build_report_pdf(±txt) → zip in-memory → StreamingResponse(zip) → скачивание.

### Состояния
Начальное — запрос; конечное — ZIP-файл; деградации — отдельные части заменяются заглушками; ошибка кейса — JSON-объект.

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| Кейс не найден | Нет кейса | JSON `{status:"error"}` | **200** (не 404!) | Верный id |
| PDF не собрался | Сбой reports/OpenAI | `report.txt`-заглушка | 200 | Логи reports |
| Граф недоступен | Сбой build_graph | `graph.json` с `error` | 200 | Проверить граф |
| Иная ошибка | Любое исключение | JSON `{status:"error",message}` | 200 | Логи (`logger.exception`) |

### Права доступа
Открыт (dev=admin). Guard нет [ФАКТ].

### Edge Cases
Кейс без видео → `video:null`, evidence «Нет транскрипта». Пустой граф → пустые массивы. Несуществующий кейс отдаёт **200 JSON** (важно: клиент должен различать ZIP vs JSON по Content-Type). Capability-gating: PDF-часть зависит от ReportLab/OpenAI, graph-часть — от graph_builder; всё деградирует мягко.

### Пример
`GET /api/cases/CASE-1042/bundle.zip` → `CASE-1042-bundle.zip` c `report.pdf`, `case.json` (полный кейс+2 сущности), `graph.json` (узлы/связи), `evidence.txt` («ДОКАЗАТЕЛЬСТВА ПО КЕЙСУ CASE-1042 ... ТРАНСКРИПТ ...»).

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Экспорт | Клик «Экспорт ZIP» | сбор 4 файлов+zip | Архив -bundle.zip |
| Деградация | Сбой части | заглушка/error-поле | Архив всё равно отдан |

---

## Сводные наблюдения по домену (кросс-функциональные [ФАКТ]/[ПРЕДПОЛОЖЕНИЕ])

1. **Отсутствие ролевых guard'ов на всех 14 функционалах** [ФАКТ — grep по `Depends(` нашёл только `get_db`]. В dev (`AUTH_ENABLED=false`) это синтетический admin; в проде доступ контролируется лишь глобальным middleware (если включён), но различие admin/analyst/viewer на уровне маршрутов НЕ обеспечивается. [ПРЕДПОЛОЖЕНИЕ: для прода требуется добавить `require_role("analyst")` на мутирующие endpoint'ы — review/bulk-review/action/status/comments].
2. **Аудит неполный:** `PATCH /cases/{id}/status` (board) не пишет `ActivityEvent` [ФАКТ `cases.py:281-288`], тогда как review/action/comments пишут. Рассинхрон трейла.
3. **Нет enum-валидации `status`** в `PATCH /status` [ФАКТ] — произвольная строка принимается и может «спрятать» кейс из канбана.
4. **`actor`/`author` берутся из тела запроса**, а не из аутентифицированного принципала [ФАКТ review.py:80, comments.py:15, workflow.py:173] — в проде это позволяет подменять авторство.
5. **N+1 запросы** в `export_cases` `cases.py:165-172` и `_queue_card` `review.py:32-43` (в отличие от оптимизированного `_briefs`) [ФАКТ].
6. **Capability-gating подтверждён:** OpenAI в отчётах/AI-выводе (фолбэк-текст) `reports.py:89-113`; DejaVu-шрифт (Helvetica fallback) `reports.py:51-60`; `EntityMonitor`/`models_ops` в action (try/except) `workflow.py:202-218`; bundle (graceful JSON/txt-заглушки) `export_bundle.py`.
7. **bundle.zip намеренно возвращает HTTP 200 при ошибках** [ФАКТ `export_bundle.py:200,257`] — клиент обязан проверять Content-Type.


---

## Домен: AI/LLM-аналитика (OpenAI/Anthropic) и семантический поиск

Все эндпоинты домена монтируются интегратором под префиксом `/api` ([ФАКТ] `backend/app/main.py:244,250`). В домене два независимых LLM-провайдера: OpenAI (`openai_llm`, чат + эмбеддинги, gated по `OPENAI_API_KEY`) и Anthropic Claude (`llm`, tool-use, gated по `ANTHROPIC_API_KEY` + пакету `anthropic`). Все эндпоинты построены по принципу capability-gating: реальный LLM при наличии ключа, иначе детерминированный фолбэк; почти все возвращают HTTP 200 даже при ошибке.

---

## 1. POST /ai/investigator — ИИ-следователь по конкретному делу

### Общая информация
- Название: ИИ-следователь (контекст одного дела).
- Назначение: диалоговый grounded-ответ по материалам конкретного дела (оценка риска, сущности, кампания, рекомендации).
- Для кого: аналитик/следователь (в dev-режиме — синтетический admin).
- Где расположен: `backend/app/routers/ai.py:55-86`; helper `backend/app/ai_intel.py`; провайдер `backend/app/providers/openai_llm.py`. Frontend: `frontend/app/copilot/page.tsx:124-137` (режим «Конкретный кейс»).

### Бизнес-логика
[ФАКТ] Решает задачу объяснимости расследования: аналитик задаёт вопрос в свободной форме, система собирает все доказательства по делу (`gather_evidence`, `ai_intel.py:83-169`) и отвечает строго по ним. Поддерживает процесс ведения дела (триаж, объяснение скоринга, подготовка к эскалации).

### Пошаговый сценарий
1. Пользователь открывает `/copilot?case=CASE-...`, выбирает режим «Конкретный кейс», вводит вопрос.
   - Frontend: `apiPost("/ai/investigator", {message, case_id})` (`copilot/page.tsx:125-128`).
2. Backend `investigator()` вызывает `ai_intel.gather_evidence(db, case_id)` — загружает `Case`, `Video`, `Campaign`, связанные `Entity` через `CaseEntity` (`ai_intel.py:88-104`).
   - Если дело не найдено → `_no_case_reply()` (HTTP 200, mode=fallback, `ai.py:39-49`).
3. Строит цитаты `build_citations(ev)` и русский контекст `evidence_to_ru_context(ev)` (`ai.py:62-63`).
4. Вызывает `openai_llm.chat(INVESTIGATOR_SYSTEM_RU, user_ru)` (`ai.py:69`).
   - Сервисы: OpenAI Chat Completions через `openai_llm.chat` (`openai_llm.py:55-115`), с кэшем/бюджетом из `llm_budget`.
5. Если `mode=="real"` и текст не пуст → отдаёт LLM-ответ; иначе детерминированный `investigator_fallback(ev, message)` (`ai.py:71-76`).

### Техническая реализация
- API: `POST /api/ai/investigator`.
- Тело: `InvestigatorRequest{case_id: str|None=None, message: str=""}` (`ai.py:34-36`, Pydantic).
- Ответ: `{reply: str, citations: [{label, ref}], mode: "real"|"fallback"}`.
- Валидации: только Pydantic-типы; пустой `message` заменяется на «Дайте оценку этому делу.» (`ai.py:65`).
- Бизнес-правила: ответ всегда grounded; промпт `INVESTIGATOR_SYSTEM_RU` запрещает вымысел (`ai_intel.py:241`).
- БД: `cases`, `videos`, `campaigns`, `entities`, `case_entities` (чтение).
- Очереди/события: нет Celery; запись метрик OpenAI в `llm_budget.record` (`openai_llm.py:108`).
- Интеграции: OpenAI; кэш/лимиты Redis (`llm_budget.py`).
- Бюджет: токены через `budget_ok`/`rpm_ok` (`openai_llm.py:84-90`).

### Sequence Diagram
Пользователь → /copilot (UI) → apiPost /ai/investigator → investigator() → ai_intel.gather_evidence → Postgres(cases/videos/entities) → openai_llm.chat → [Redis cache/budget] → OpenAI API → reply+citations → UI.

### Состояния
- Начальное: запрос с case_id.
- Промежуточные: evidence собран → контекст построен → LLM-вызов (или cache hit / budget-block).
- Конечное: `mode=real` (LLM) | `mode=fallback` (детерминированный/нет дела/ошибка).

### Ошибки
| Ошибка | Причина | Реакция системы | Исправление (HTTP) |
|---|---|---|---|
| Дело не найдено | неверный/пустой case_id | `_no_case_reply`, mode=fallback (200) | передать валидный case_id |
| Нет ключа OpenAI | `OPENAI_API_KEY` не задан | детерминированный fallback (200) | задать ключ |
| Бюджет токенов исчерпан | дневной лимит превышен | fallback, reason="budget" (200) | поднять `openai_daily_token_budget` |
| Rate limit | `openai_rpm_limit` превышен | fallback, reason="rate_limit" (200) | подождать минуту |
| Внутренняя ошибка | исключение | «внутренняя ошибка… позже», mode=fallback (200) | повторить |
| Невалидное тело | ошибка Pydantic | 422 Unprocessable Entity | исправить JSON |

### Права доступа
[ФАКТ] В коде эндпоинта нет `Depends` на роль — доступ контролируется только опциональным middleware (`AUTH_ENABLED`, `main.py:198`). [ПРЕДПОЛОЖЕНИЕ] При `AUTH_ENABLED=false` (dev) — синтетический admin, доступ всем; при включённой авторизации доступ имеют аутентифицированные роли (admin/analyst/viewer).

### Edge Cases
- Пустые данные: пустой message → запрос «Дайте оценку…»; дело без видео/сущностей → evidence с нулями, fallback корректен.
- Некорректные данные: невалидный case_id → graceful 404-эквивалент в теле (200).
- Потеря соединения с OpenAI: `chat` ловит исключение → fallback (`openai_llm.py:112-115`).
- Дубликаты: одинаковый запрос обслуживается из Redis-кэша (`openai_llm.py:78-81`), `cached:true`.
- Конкурентность: stateless, безопасно.
- Деградация: нет ключа/пакета OpenAI → `mode=fallback` (детерминированный русский ответ).

### Пример
Запрос: `{case_id:"CASE-2026-0001", message:"Почему высокий риск?"}`. evidence: риск 92, категория Investment Fraud, 3 сущности, кампания. Без ключа → fallback: «Дело CASE-2026-0001, риск 92/100 (критический)… доминирующий канал — речь…», citations `[{label:"CASE-2026-0001", ref:"/cases/CASE-2026-0001"}, ...]`, `mode:"fallback"`.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Вопрос по делу | gather_evidence | контекст |
| 2 | — | openai_llm.chat | LLM/fallback ответ |
| 3 | Читает ответ | citations на /cases | grounded ответ |

---

## 2. GET /ai/executive-summary/{case_id} — резюме для руководства

### Общая информация
- Название: Исполнительное резюме по делу.
- Назначение: сжатое резюме дела для нетехнического читателя.
- Для кого: руководитель/аналитик.
- Где: `backend/app/routers/ai.py:92-118`; helpers `EXEC_SUMMARY_SYSTEM_RU`, `exec_summary_user_ru`, `exec_summary_fallback` (`ai_intel.py:361-378`).

### Бизнес-логика
[ФАКТ] Готовит управленческое резюме (для брифа/отчёта) по доказательной базе дела без технического жаргона.

### Пошаговый сценарий
1. Клиент вызывает `GET /api/ai/executive-summary/{id}`.
2. `gather_evidence` (если нет дела → `{summary:"Дело {id} не найдено.", mode:"fallback"}`, `ai.py:97-100`).
3. `openai_llm.chat(EXEC_SUMMARY_SYSTEM_RU, exec_summary_user_ru(ev))` (`ai.py:102-105`).
4. real-ветка → текст LLM; иначе `exec_summary_fallback(ev)` (`ai.py:107-110`).

### Техническая реализация
- API: `GET /api/ai/executive-summary/{case_id}`.
- Тело: нет (path-параметр).
- Ответ: `{summary: str, mode: "real"|"fallback"}`.
- Валидации: нет тела; case_id — строка пути.
- БД: `cases/videos/campaigns/entities` (чтение).
- Интеграции: OpenAI + Redis-бюджет.

### Sequence Diagram
Клиент → GET /ai/executive-summary/{id} → gather_evidence → Postgres → openai_llm.chat → OpenAI → {summary, mode}.

### Состояния
Начальное: case_id. Промежуточное: evidence/LLM. Конечное: summary real|fallback|«не найдено»|«внутренняя ошибка» (`ai.py:111-118`).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Дело не найдено | неверный id | summary="…не найдено", fallback (200) | валидный id |
| Нет ключа/бюджет/rate | gating | fallback-резюме (200) | задать ключ/лимиты |
| Исключение | внутренняя | «Не удалось сформировать резюме…» (200) | повторить |

### Права доступа
Аналогично п.1 (нет ролевого Depends; контроль через `AUTH_ENABLED`).

### Edge Cases
Дело без summary → fallback по полям evidence; OpenAI down → fallback; кэш дедуплицирует повтор.

### Пример
`GET /ai/executive-summary/CASE-2026-0001` без ключа → `{summary:"Дело CASE-2026-0001 классифицировано как инвестиционное мошенничество, критический риск 92/100…", mode:"fallback"}`.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Запрос резюме | gather_evidence | контекст |
| 2 | — | chat/fallback | summary |

---

## 3. GET /ai/forecast/{case_id} — прогноз охвата

### Общая информация
- Название: Прогноз распространения (reach forecast).
- Назначение: оценка охвата контента на 7 и 30 дней + нарратив.
- Для кого: аналитик (приоритезация реагирования).
- Где: `backend/app/routers/ai.py:124-166`; модель `forecast_model` (`ai_intel.py:453-499`), промпт `FORECAST_SYSTEM_RU` (`ai_intel.py:502`).

### Бизнес-логика
[ФАКТ] Детерминированная логистическая модель роста (`ai_intel.py:478-489`) даёт числа; LLM добавляет лишь нарратив. Поддерживает решение «насколько срочно гасить распространение».

### Пошаговый сценарий
1. `GET /api/ai/forecast/{id}`.
2. `gather_evidence`; нет дела → нулевой прогноз + «не найдено» (`ai.py:128-135`).
3. `forecast_model(ev)`: current_views, engagement, age_decay, capacity → reach_7d/30d (детерминированно).
4. `openai_llm.chat(FORECAST_SYSTEM_RU, forecast_user_ru(ev, model))` для нарратива (`ai.py:139-142`).
5. real → LLM-нарратив; иначе `forecast_fallback_narrative` (`ai.py:144-147`). Числа всегда из модели.

### Техническая реализация
- API: `GET /api/ai/forecast/{case_id}`.
- Ответ: `{current_views, reach_7d, reach_30d, narrative, mode}`.
- Бизнес-правила: монотонность reach_7d≤reach_30d (`ai_intel.py:488-489`); daily_rate ограничен 0.005–0.30 (`ai_intel.py:472`).
- БД: `cases/videos/campaigns` (чтение). Интеграции: OpenAI (только нарратив).

### Sequence Diagram
Клиент → GET /ai/forecast/{id} → gather_evidence → forecast_model (детерминир.) → openai_llm.chat (нарратив) → OpenAI → {numbers + narrative, mode}.

### Состояния
Начальное: case_id. Промежуточное: model посчитан → нарратив (LLM/fallback). Конечное: прогноз real|fallback; нулевой при «не найдено»/ошибке (`ai.py:156-166`).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Дело не найдено | id неверен | нули + «не найдено» (200) | валидный id |
| OpenAI недоступен | gating/сеть | числа реальные, нарратив fallback (200) | задать ключ |
| Исключение | внутренняя | нули + «не удалось построить прогноз» (200) | повторить |

### Права доступа
Как п.1.

### Edge Cases
views=0 → capacity≥current+5000 (`ai_intel.py:476`), рост от базы 1; нет publish_date → days считается через `_days_since`; старый контент → насыщение (age_decay).

### Пример
views=120000, риск 92, кампания reach 500k → reach_7d≈210k, reach_30d≈680k, нарратив о вирусном риске. mode зависит от ключа.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Запрос прогноза | forecast_model | числа |
| 2 | — | chat/fallback | нарратив |

---

## 4. POST /ai/analyst — ИИ-аналитик по всей платформе (RAG)

### Общая информация
- Название: ИИ-аналитик (общеплатформенный, режим «Весь массив данных»).
- Назначение: ответы по всей базе — сводка, топ-риски, поиск по сущности (кошелёк/@канал/домен/телефон/e-mail).
- Для кого: аналитик.
- Где: `backend/app/routers/ai.py` → нет; реально `backend/app/routers/analyst.py:333-372`. Frontend: `copilot/page.tsx:100-112`.

### Бизнес-логика
[ФАКТ] Собирает платформенную сводку (`_platform_stats`, `analyst.py:105-137`), топ-кейсы по риску (`_top_cases`), и при наличии в тексте значения сущности — связанные дела/аккаунты через `Entity`+`CaseEntity`+`Video` (`_find_by_entity`, `analyst.py:144-192`). Поддерживает кросс-кейсовое расследование и стратегический обзор.

### Пошаговый сценарий
1. Пользователь в режиме «Весь массив данных» вводит вопрос → `apiPost("/ai/analyst", {message})` (`copilot/page.tsx:101-103`). При ошибке fallback на `/copilot` (`page.tsx:113-121`).
2. Backend `analyst()`: собирает stats + top_cases (`analyst.py:337-338`).
3. `_extract_entity_candidates(message)` — регексы для @канал/email/домен/кошелёк/телефон (`analyst.py:66-95`).
4. Если есть кандидаты → `_find_by_entity` ищет `Entity.value ILIKE` (`analyst.py:154-156`) и связанные дела/аккаунты.
5. `_citations` строит ссылки; контекст RU → `openai_llm.chat(ANALYST_SYSTEM_RU, user_ru)` (`analyst.py:356`).
6. real → LLM; иначе `_fallback_reply` (`analyst.py:361`).

### Техническая реализация
- API: `POST /api/ai/analyst`.
- Тело: `AnalystRequest{message: str=""}` (`analyst.py:58-59`).
- Ответ: `{reply, citations:[{label, ref}], mode}`.
- Бизнес-правила: промпт `ANALYST_SYSTEM_RU` запрещает вымысел (`analyst.py:35-42`).
- БД: `cases`, `campaigns`, `accounts`, `entities`, `case_entities`, `videos` (чтение).
- Интеграции: OpenAI + Redis-бюджет.

### Sequence Diagram
Пользователь → /copilot (mode=all) → apiPost /ai/analyst → analyst() → _platform_stats/_top_cases/_find_by_entity → Postgres → openai_llm.chat → OpenAI → reply+citations.

### Состояния
Начальное: message. Промежуточное: stats+entity-hit → контекст → LLM/fallback. Конечное: mode=real|fallback; при исключении — «внутренняя ошибка», fallback (`analyst.py:363-372`).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Нет ключа/бюджет/rate | gating | `_fallback_reply` (200) | задать ключ/лимиты |
| Сущность не найдена | нет совпадения | общая сводка + просьба уточнить (200) | уточнить значение |
| Исключение | внутренняя | «внутренняя ошибка… позже» (200) | повторить |
| Невалидное тело | Pydantic | 422 | исправить JSON |

### Права доступа
Как п.1 (нет ролевого Depends).

### Edge Cases
Пустой message → «Дай сводку по платформе» (`analyst.py:352`); регекс домена может цеплять e-mail/мусор — фильтр по `_norm` и длине ≥4 (`analyst.py:88,159`); пустая база → нулевая сводка корректна; повтор — Redis-кэш.

### Пример
`{message:"Найди дела с кошельком TQn9Y2khEsLJW1ChVWFMSMeRDow5Kcbk1c"}` → найдена Entity(wallet, risk 88), 4 дела → `reply:"По значению «TQn9…» (тип: wallet, риск 88) найдено 4 связанных дел…"`, citations с entity и кейсами, mode зависит от ключа.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Вопрос по платформе | stats + extract entity | контекст |
| 2 | — | find_by_entity / chat | связанные дела/ответ |

---

## 5. GET /ai/analyst/suggestions — стартовые вопросы аналитика

### Общая информация
- Название: Подсказки для ИИ-аналитика.
- Назначение: статический список стартовых вопросов (RU).
- Для кого: аналитик (UI чата).
- Где: `backend/app/routers/analyst.py:378-380`; константа `SUGGESTIONS` (`analyst.py:44-52`). Frontend: `copilot/page.tsx:63-77`.

### Бизнес-логика
[ФАКТ] Помогает пользователю начать диалог; чисто справочный, без БД/LLM.

### Пошаговый сценарий
1. UI на маунте делает `apiGet("/ai/analyst/suggestions")` (`page.tsx:65`).
2. Backend возвращает `{suggestions: [...]}`; при ошибке UI использует `ALL_STARTERS_FALLBACK` (`page.tsx:71-73`).

### Техническая реализация
- API: `GET /api/ai/analyst/suggestions`. Тело: нет. Ответ: `{suggestions: list[str]}`. БД/очереди/интеграции: нет.

### Sequence Diagram
UI(mount) → apiGet /ai/analyst/suggestions → analyst_suggestions() → {suggestions}.

### Состояния
Начальное: запрос. Конечное: всегда статический список (200).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Сетевой сбой | недоступность сервера | UI: резервные русские примеры | повтор |

### Права доступа
Публично в рамках платформы (нет Depends).

### Edge Cases
Эндпоинт детерминированный; деградации нет. UI имеет собственный fallback.

### Пример
`GET /ai/analyst/suggestions` → `{"suggestions":["Сколько активных дел и сколько из них критических?", ...]}`.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Открывает чат | возврат списка | кнопки-стартеры |

---

## 6. POST /ai/classify — классификация схемы мошенничества

### Общая информация
- Название: LLM-классификация типа схемы.
- Назначение: определить категорию мошенничества по тексту.
- Для кого: аналитик / автоматический пайплайн.
- Где: `backend/app/routers/classify.py:30-53`; `openai_llm.classify` (`openai_llm.py:123-156`); fallback `risk_engine.detect_category`.

### Бизнес-логика
[ФАКТ] LLM при наличии ключа определяет одну из 5 категорий (`CATEGORIES_RU`, `openai_llm.py:118-120`); иначе лексический детектор. Поддерживает разметку/триаж контента.

### Пошаговый сценарий
1. `POST /api/ai/classify {text}`.
2. Пустой текст → дефолт «Investment Fraud», fallback (`classify.py:34-36`).
3. Если `openai_llm.available()` → `classify(text)`; real → возврат полного JSON (`classify.py:38-41`).
4. Иначе → `detect_category(text)` лексически (`classify.py:46-49`).

### Техническая реализация
- API: `POST /api/ai/classify`.
- Тело: `ClassifyBody{text: str}` (`classify.py:26-27`).
- Ответ real: `{mode:"real", category, language, scheme, indicators[], confidence}`; fallback: `{category, mode:"fallback"}`.
- Бизнес-правила: категория вне `CATEGORIES_RU` приводится к «Investment Fraud» (`openai_llm.py:147-148`); текст обрезается до 4000 (`openai_llm.py:142`).
- БД: нет. Интеграции: OpenAI + бюджет; fallback — `risk_engine`.

### Sequence Diagram
Клиент → POST /ai/classify → available? → openai_llm.classify → OpenAI(JSON) → {category,...} | detect_category → {category, fallback}.

### Состояния
Начальное: text. Промежуточное: LLM JSON-парсинг. Конечное: real|fallback.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Пустой текст | text="" | дефолт-категория, fallback (200) | передать текст |
| LLM ошибка/невалидный JSON | сеть/формат | лог + лексический fallback (200) | повтор/ключ |
| Невалидное тело | Pydantic | 422 | исправить JSON |

### Права доступа
Как п.1.

### Edge Cases
LLM вернул мусорный JSON → `json.loads` падает → fallback (`openai_llm.py:154-156`); бюджет исчерпан → chat вернёт fallback → лексический детектор; длинный текст обрезается.

### Пример
`{text:"Гарантирую 300% за неделю, успей вложиться!"}` без ключа → `{category:"Investment Fraud", mode:"fallback"}`; с ключом → `{mode:"real", category:"Investment Fraud", scheme:"...", indicators:["гарантированная доходность","срочность"], confidence:91}`.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Отправляет текст | classify/detect | категория |

---

## 7. POST /cases/{id}/translate — перевод транскрипта на русский

### Общая информация
- Название: Перевод транскрипта дела.
- Назначение: перевести транскрипт видео дела на русский.
- Для кого: аналитик.
- Где: `backend/app/routers/classify.py:56-81`; `openai_llm.translate_ru` (`openai_llm.py:213-222`).

### Бизнес-логика
[ФАКТ] Делает иноязычный контент читаемым; при отсутствии ключа возвращает исходный текст без перевода.

### Пошаговый сценарий
1. `POST /api/cases/{id}/translate`.
2. `db.get(Case, id)`; нет → `{text:"", mode:"fallback", error:"Кейс не найден"}` (`classify.py:59-61`).
3. Загружает `case.video.transcript`; пусто → `{text:"", mode:"fallback"}` (`classify.py:70-71`).
4. Если ключ → `translate_ru(source_text)`; real+text → перевод (`classify.py:74-77`).
5. Иначе → исходный текст + `source_lang:"unknown"` (`classify.py:81`).

### Техническая реализация
- API: `POST /api/cases/{case_id}/translate`. Тело: нет.
- Ответ: `{text, mode, [error|source_lang]}`.
- Бизнес-правила: текст обрезается до 6000 при переводе (`openai_llm.py:220`).
- БД: `cases`, `videos` (чтение). Интеграции: OpenAI + бюджет.

### Sequence Diagram
Клиент → POST /cases/{id}/translate → db.get(Case) → video.transcript → translate_ru → OpenAI → {text, mode} | исходный текст.

### Состояния
Начальное: case_id. Промежуточное: транскрипт получен. Конечное: real(перевод) | fallback(исходник/пусто/нет дела).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Кейс не найден | неверный id | error, fallback (200) | валидный id |
| Нет транскрипта | video пуст | text="", fallback (200) | дождаться ASR |
| LLM ошибка | сеть/gating | исходный текст, fallback (200) | задать ключ |

### Права доступа
Как п.1.

### Edge Cases
Видео отсутствует → загрузка обёрнута try/except (`classify.py:64-68`); длинный транскрипт обрезается до 6000; бюджет → возврат исходника.

### Пример
`POST /cases/CASE-1/translate` (транскрипт на казахском, есть ключ) → `{text:"Всем привет, сегодня расскажу про инвестиции...", mode:"real"}`.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Запрос перевода | load transcript | исходник |
| 2 | — | translate_ru | RU-текст |

---

## 8. POST /copilot — investigative copilot v1 (rule-based, без LLM)

### Общая информация
- Название: Copilot v1 (детерминированный, англоязычный).
- Назначение: grounded-ответы по делу/платформе на основе ключевых слов вопроса.
- Для кого: аналитик; используется как UI-фолбэк (`copilot/page.tsx:113-121,138-147`).
- Где: `backend/app/routers/copilot.py:22-108`.

### Бизнес-логика
[ФАКТ] Полностью без LLM: разбирает `msg` по ключевым словам (entit/risk/campaign/recommend/why) и собирает ответ из полей `Case`/`Campaign`/`Entity`. Резервный канал, когда `/ai/investigator` или `/ai/analyst` недоступны.

### Пошаговый сценарий
1. `POST /api/copilot {message, case_id?}`.
2. Если case_id → грузит `Case`, `Video`, связанные `Entity` (`copilot.py:25-37`).
3. По ключевым словам формирует reply (сущности/риск/кампания/рекомендации/why) (`copilot.py:39-83`).
4. Без case_id → платформенные вопросы (топ-кампания, статус) (`copilot.py:85-106`).

### Техническая реализация
- API: `POST /api/copilot`. Тело: `CopilotRequest{message: str, case_id: str|None=None}` (`schemas.py:183-185`).
- Ответ: `{reply, citations, suggestions}` (англ. SUGGESTIONS).
- БД: `cases`, `videos`, `campaigns`, `entities`, `case_entities`. Интеграции: нет (без LLM).

### Sequence Diagram
Клиент → POST /copilot → db.get(Case/Video/Entities) → keyword-rules → {reply, citations, suggestions}.

### Состояния
Начальное: message(+case_id). Конечное: rule-based reply (200).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Невалидное тело | нет message | 422 | передать message |
| case_id отсутствует | not found | переход в платформенную ветку | — |
| `video` None при campaign | нет видео | возможен доступ к `video.campaign_id` при отсутствии видео | [ПРЕДПОЛОЖЕНИЕ] риск AttributeError, не обёрнут try (`copilot.py:63`) |

### Права доступа
Как п.1.

### Edge Cases
[ПРЕДПОЛОЖЕНИЕ] `copilot.py:49` оператор приоритета: `"risk score" in msg or "explain" in msg and "risk" in msg` — `and` связывает сильнее, ветка может срабатывать неожиданно. Нет глобального try/except — исключение даст 500 (в отличие от остальных эндпоинтов домена).

### Пример
`{message:"explain risk score", case_id:"CASE-1"}` → «The risk score for CASE-1 is 92/100 (confidence 88%)… dominant driver is the network channel…».

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Вопрос | keyword-rules | grounded reply |

---

## 9. POST /copilot/v2 — Claude tool-use copilot (Anthropic)

### Общая информация
- Название: Copilot v2 (Anthropic Claude + RAG + tool-use).
- Назначение: агентный grounded-ответ с реальными вызовами инструментов к БД.
- Для кого: аналитик.
- Где: `backend/app/routers/copilot_v2.py:416-435`; провайдер `backend/app/providers/llm.py`; RAG `backend/app/copilot_rag.py`.

### Бизнес-логика
[ФАКТ] Запускает цикл tool-use (до `_MAX_TOOL_ITERATIONS=6`, `copilot_v2.py:41`) с моделью Claude (`COPILOT_MODEL`, по умолчанию `claude-sonnet-4-6`, `llm.py:49,55-57`). 5 инструментов (`search_cases`, `search_entities`, `search_graph`, `get_campaign`, `get_alerts`), каждый — реальный запрос к БД через `copilot_rag` (`copilot_v2.py:165-206`). Системный промпт запрещает вымысел и требует цитат (`copilot_v2.py:51-70`).

### Пошаговый сценарий
1. `POST /api/copilot/v2 {message, case_id?}`.
2. `llm.is_real()`? (есть пакет `anthropic` И `ANTHROPIC_API_KEY`, `llm.py:64-74`). Нет → `_fallback_answer` (rule-based, grounded, `copilot_v2.py:253-337`).
3. real → `_run_tool_loop`: `copilot_rag.retrieve` сеет evidence (`copilot_v2.py:344`), строит user-сообщение, вызывает `llm.complete(system, messages, tools)` (`llm.py:213-277`).
4. Если `stop_reason=="tool_use"` → диспатчит каждый tool через `_dispatch_tool` → реальные запросы к БД → результаты возвращаются модели в `tool_result`-блоках (`copilot_v2.py:383-396`).
5. Цикл повторяется до финального ответа или лимита итераций.
6. Сбор цитат `_collect_citations` (`copilot_v2.py:219-247`); запись capability `record(_PROVIDER,...)`.
7. Любой сбой LLM в середине цикла → деградация в `_fallback_answer` (`copilot_v2.py:362-365`).

### Техническая реализация
- API: `POST /api/copilot/v2`. Тело: `CopilotRequest{message, case_id?}`.
- Ответ: `{reply, citations, suggestions, mode:"real"|"fallback"|"disabled", tool_trace:[{name,input}]}`.
- Инструменты: Anthropic input_schema (`copilot_v2.py:75-159`).
- max_tokens: `COPILOT_MAX_TOKENS` или 1500 (`llm.py:249-253`).
- БД: `cases`, `entities`, `case_entities`, `campaigns`, `alerts`, `accounts`, `videos` (через `copilot_rag`).
- События: `app.capabilities.record("copilot-v2", ...)` и `record("copilot-llm", ...)` (`copilot_v2.py:373,400`; `llm.py`).
- Интеграции: Anthropic Messages API (`llm.py:267`).

### Sequence Diagram
Пользователь → POST /copilot/v2 → llm.is_real? → copilot_rag.retrieve(Postgres) → llm.complete → Anthropic API → [tool_use] → _dispatch_tool → copilot_rag.search_*(Postgres) → tool_result → Anthropic → final → {reply, citations, tool_trace}.

### Состояния
Начальное: запрос. Промежуточные: retrieve seed → N итераций tool-use. Конечное: `mode=real` (финал/лимит итераций) | `mode=fallback` (нет ключа/сбой) | `mode=disabled` (двойной сбой, `copilot_v2.py:428-435`).

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| Нет ANTHROPIC_API_KEY | gating | `_fallback_answer`, mode=fallback (200) | задать ключ |
| Нет пакета anthropic | модуль не установлен | mode=disabled в status; fallback в copilot/v2 (200) | установить пакет |
| API/сеть Anthropic | сбой в цикле | деградация в fallback (200) | повтор |
| Tool failed | ошибка запроса | `{error:...}` модели, цикл продолжается (`copilot_v2.py:203-205`) | — |
| Лимит итераций | 6 итераций | частичный ответ + цитаты, mode=real (200) | переформулировать |
| Двойной сбой | exc в fallback | mode=disabled, reason (200) | проверить БД |
| Невалидное тело | Pydantic | 422 | исправить JSON |

### Права доступа
Как п.1 (нет ролевого Depends).

### Edge Cases
- Пустой evidence (нет case_id) → подсказка использовать инструменты (`copilot_v2.py:211-212`).
- Невалидный ответ модели (нормализация) → `_disabled_result` mode=fallback (`llm.py:273-277`).
- Дубликаты цитат дедуплицируются по ref (`copilot_v2.py:224-228`).
- Деградация: эндпоинт никогда не отдаёт 500 (тройная обёртка, `copilot_v2.py:419-435`).
- thinking-блоки и неизвестные блоки безопасно конвертируются (`llm.py:143-155`).

### Пример
`{message:"Show linked entities", case_id:"CASE-1"}` с ключом: модель вызывает `search_entities(case_id="CASE-1")` → БД вернёт 3 кошелька/канала → финальный reply со ссылками `/entities/...`, `tool_trace:[{name:"search_entities",input:{case_id:"CASE-1"}}]`, `mode:"real"`. Без ключа → rule-based fallback из retrieved chunks.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Вопрос | retrieve seed | evidence |
| 2 | — | llm.complete + tools | tool calls |
| 3 | — | dispatch к БД | tool results |
| 4 | Читает ответ | final + citations | grounded ответ |

---

## 10. GET /copilot/v2/status — статус Claude-бэкенда

### Общая информация
- Название: Статус copilot v2.
- Назначение: сообщить, активен ли реальный Claude и какие инструменты доступны.
- Для кого: фронтенд/devops/аналитик.
- Где: `backend/app/routers/copilot_v2.py:438-446`.

### Бизнес-логика
[ФАКТ] Диагностический эндпоинт: режим провайдера, имя модели, список инструментов, наличие ключа.

### Пошаговый сценарий
1. `GET /api/copilot/v2/status`.
2. Возвращает `llm.mode()`, `llm.model_name()` (если real), имена tools, `has_key=bool(env("ANTHROPIC_API_KEY"))`.

### Техническая реализация
- API: `GET /api/copilot/v2/status`. Тело: нет.
- Ответ: `{mode, model, tools:[...], has_key}`.
- БД/очереди: нет. Интеграции: проверка `anthropic`/ключа (без сетевого вызова).

### Sequence Diagram
Клиент → GET /copilot/v2/status → llm.mode()/model_name()/env → {mode, model, tools, has_key}.

### Состояния
Начальное: запрос. Конечное: статус (200).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| — | детерминированный | всегда 200 | — |

### Права доступа
Как п.1. [ПРЕДПОЛОЖЕНИЕ] раскрывает только факт наличия ключа (bool), не значение — безопасно.

### Edge Cases
Нет пакета → mode="disabled", model="". Нет ключа → mode="fallback", has_key=false.

### Пример
`GET /copilot/v2/status` (ключ задан) → `{"mode":"real","model":"claude-sonnet-4-6","tools":["search_cases","search_entities","search_graph","get_campaign","get_alerts"],"has_key":true}`.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Проверка статуса | llm.mode | статус JSON |

---

## 11. GET /cases/{id}/manipulation — индекс манипуляции

### Общая информация
- Название: Индекс манипуляции.
- Назначение: оценка 5 манипулятивных факторов (срочность, давление, доход, FOMO, эмоции).
- Для кого: аналитик.
- Где: `backend/app/routers/case_intel.py:77-124`; детерминированно `intel_metrics.manipulation_index`; LLM-уточнение через `openai_llm.chat`.

### Бизнес-логика
[ФАКТ] Детерминированный движок даёт базовый индекс; LLM при наличии ключа уточняет факторы и блендится 50/50 (`_blend_factors`, `case_intel.py:153-168`). Поддерживает обоснование серьёзности дела.

### Пошаговый сценарий
1. `GET /api/cases/{id}/manipulation`.
2. `_load_case`; нет → `{index:0, breakdown:[], fallback, error}` (`case_intel.py:81-83`).
3. `M.manipulation_index(transcript, title, summary, indicators, base_risk)` (`case_intel.py:87-93`).
4. Если ключ → LLM возвращает JSON `{urgency,pressure,income,fomo,emotion}` → `_parse_factor_json` → `_blend_factors`, mode=real (`case_intel.py:97-120`).

### Техническая реализация
- API: `GET /api/cases/{case_id}/manipulation`.
- Ответ: `{index, breakdown:[{factor,score}], mode}`.
- Бизнес-правила: веса факторов (`case_intel.py:155`); значения клампятся 0-100.
- БД: `cases`, `videos` (чтение). Интеграции: OpenAI (уточнение) + бюджет.

### Sequence Diagram
Клиент → GET /cases/{id}/manipulation → _load_case → Postgres → M.manipulation_index → [openai_llm.chat → OpenAI → blend] → {index, breakdown, mode}.

### Состояния
Начальное: case_id. Промежуточное: детерминированный индекс → опц. LLM-бленд. Конечное: mode=real|fallback; index=0 при «не найдено»/ошибке.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Дело не найдено | id неверен | index=0, fallback, error (200) | валидный id |
| LLM невалидный JSON | формат | `_parse_factor_json` None → остаётся детерминированный (200) | — |
| Исключение | внутренняя | index=0, fallback, error (200) | повтор |

### Права доступа
Как п.1.

### Edge Cases
Нет транскрипта/видео → индекс по summary/indicators; LLM сбой не понижает корректность (всегда есть детерминированный результат).

### Пример
`GET /cases/CASE-1/manipulation` (ключ) → `{index:81.4, breakdown:[{factor:"Обещания дохода",score:88},...], mode:"real"}`.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Запрос индекса | manipulation_index | базовый индекс |
| 2 | — | LLM blend | уточнённый индекс |

---

## 12. GET /cases/{id}/comments-analysis — анализ комментариев

### Общая информация
- Название: Анализ комментариев (синтетических).
- Назначение: оценка сигналов аудитории (намерение платить, доверие, обман, вовлечённость).
- Для кого: аналитик.
- Где: `backend/app/routers/case_intel.py:174-231`; `intel_metrics.synth_comments`/`analyze_comments`; LLM-уточнение.

### Бизнес-логика
[ФАКТ] Для собранных кейсов генерирует синтетические комментарии и анализирует; для ручных/загруженных (`src_upload`/`src_manual`) комментарии НЕ выдумываются (mode="none", `case_intel.py:187-193`). Оценивает вероятность реального ущерба для аудитории.

### Пошаговый сценарий
1. `GET /api/cases/{id}/comments-analysis`.
2. `_load_case`; нет → low/0/fallback (`case_intel.py:178-183`).
3. Если source ручной/загрузка → `mode:"none"` с пояснением (`case_intel.py:187-193`).
4. Иначе `synth_comments` + `analyze_comments` (`case_intel.py:195-196`).
5. Если ключ → LLM JSON `{intent_to_pay,trust,deception,engagement}` → `_reblend_signals`, mode=real (`case_intel.py:199-216`).

### Техническая реализация
- API: `GET /api/cases/{case_id}/comments-analysis`.
- Ответ: `{engagement, probability, signals:{...}, sample_comments:[...], mode}`.
- Бизнес-правила: probability = intent*0.45+trust*0.25+deception*0.30 (`case_intel.py:254-255`); уровни engagement по порогам 70/40.
- БД: `cases`, `videos`. Интеграции: OpenAI + бюджет.

### Sequence Diagram
Клиент → GET /cases/{id}/comments-analysis → _load_case → source-check → synth_comments/analyze → [openai_llm.chat → blend] → {signals, probability, mode}.

### Состояния
Начальное: case_id. Промежуточное: синтетика → анализ → опц. LLM. Конечное: mode=real|fallback|none.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Дело не найдено | id неверен | low/0, fallback, error (200) | валидный id |
| Ручной/загруженный кейс | нет сбора | mode="none", note (200) | — (по дизайну) |
| LLM невалидный JSON | формат | детерминированный остаётся (200) | — |
| Исключение | внутренняя | low/0, fallback, error (200) | повтор |

### Права доступа
Как п.1.

### Edge Cases
[ФАКТ] Честность данных: для не-собранных источников комментарии не фабрикуются. LLM-сбой не ломает результат.

### Пример
`GET /cases/CASE-1/comments-analysis` (собран, ключ) → `{engagement:"high", probability:74.2, signals:{intent_to_pay:80,trust:60,deception:71,engagement:78}, sample_comments:[...], mode:"real"}`.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Запрос анализа | source-check | none/анализ |
| 2 | — | synth+analyze+LLM | сигналы |

---

## 13. GET /cases/{id}/damage — оценка потенциального ущерба

### Общая информация
- Название: Оценка потенциального ущерба.
- Назначение: уровень и факторы потенциального ущерба (охват, аккаунты, контакты).
- Для кого: аналитик.
- Где: `backend/app/routers/case_intel.py:265-287`; `intel_metrics.damage_assessment`. Без LLM.

### Бизнес-логика
[ФАКТ] Полностью детерминированно: вход — views/likes/shares видео, число вовлечённых аккаунтов (через кампанию, `_linked_account_count`, `case_intel.py:58-72`), число контактных сущностей. Поддерживает приоритезацию.

### Пошаговый сценарий
1. `GET /api/cases/{id}/damage`.
2. `_load_case`; нет → low/0 (`case_intel.py:269-270`).
3. Считает `entities`, `account_count` → `M.damage_assessment(...)` (`case_intel.py:272-283`).

### Техническая реализация
- API: `GET /api/cases/{case_id}/damage`.
- Ответ: `{level, score, factors:[...]}` (структура из `damage_assessment`).
- БД: `cases`, `videos`, `entities`, `case_entities`. Интеграции: нет (без LLM).

### Sequence Diagram
Клиент → GET /cases/{id}/damage → _load_case → _linked_entities/_linked_account_count → Postgres → M.damage_assessment → {level, score, factors}.

### Состояния
Начальное: case_id. Конечное: оценка | low/0 при «не найдено»/ошибке.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Дело не найдено | id неверен | low/0, error (200) | валидный id |
| Исключение | внутренняя | low/0, factors=[], error (200) | повтор |

### Права доступа
Как п.1.

### Edge Cases
Нет видео → account_count=0 (`case_intel.py:60`); нет кампании → 1 аккаунт; нет сущностей → contact_count=0. LLM не используется — деградации по ключу нет.

### Пример
`GET /cases/CASE-1/damage` → `{level:"high", score:78, factors:["Охват 120000 просмотров","5 связанных аккаунтов","3 контактные сущности"]}`.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Запрос ущерба | damage_assessment | level+score |

---

## 14. GET /cases/{id}/scheme-timeline — хронология схемы

### Общая информация
- Название: Хронология схемы.
- Назначение: временная линия событий дела (публикация, извлечение сущностей, кампания).
- Для кого: аналитик.
- Где: `backend/app/routers/case_intel.py:293-332`; `intel_metrics.scheme_timeline`. Без LLM.

### Бизнес-логика
[ФАКТ] Для ручных/загруженных кейсов — только реальные события (`case_intel.py:303-317`); для собранных — построенная хронология с кампанией. Поддерживает реконструкцию развития схемы.

### Пошаговый сценарий
1. `GET /api/cases/{id}/scheme-timeline`.
2. `_load_case`; нет → `{events:[], error}` (`case_intel.py:297-298`).
3. Ручной/загрузка → события «добавлен в систему» + «извлечены сущности» (`case_intel.py:303-317`).
4. Иначе → `M.scheme_timeline(publish_date, entities, campaign_first_seen, campaign_name, views)` (`case_intel.py:323-329`).

### Техническая реализация
- API: `GET /api/cases/{case_id}/scheme-timeline`.
- Ответ: `{events:[{date,title,detail}], [error]}`.
- БД: `cases`, `videos`, `campaigns`, `entities`, `case_entities`. Интеграции: нет.

### Sequence Diagram
Клиент → GET /cases/{id}/scheme-timeline → _load_case → source-check → _linked_entities/Campaign → M.scheme_timeline → {events}.

### Состояния
Начальное: case_id. Конечное: events | пусто при «не найдено»/ошибке.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Дело не найдено | id неверен | events=[], error (200) | валидный id |
| Исключение | внутренняя | events=[], error (200) | повтор |

### Права доступа
Как п.1.

### Edge Cases
Нет publish_date → берётся `case.created_at` (`case_intel.py:305`); нет кампании → события без неё; ручной кейс с сущностями → 2 события.

### Пример
`GET /cases/CASE-1/scheme-timeline` (собран) → `{events:[{date:"2026-05-01...",title:"Публикация видео"},{...,"Извлечены кошельки"},{...,"Атрибутирована кампания «Profit Network»"}]}`.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Запрос таймлайна | source-check | events |

---

## 15. GET /cases/{id}/similar — похожие дела (семантический поиск)

### Общая информация
- Название: Похожие дела («more like this»).
- Назначение: топ-6 наиболее похожих дел.
- Для кого: аналитик.
- Где: `backend/app/routers/similar.py:30-44`; движок `intel_embeddings.similar_cases` (`intel_embeddings.py:355+`).

### Бизнес-логика
[ФАКТ] Сначала пробует семантику через эмбеддинги OpenAI (косинус, `_similar_by_embeddings`, `intel_embeddings.py:176-235`), иначе детерминированную эвристику (общие сущности Jaccard + категория + близость риска, `_heuristic_score`, `intel_embeddings.py:269-301`). Помогает находить связанные схемы.

### Пошаговый сценарий
1. `GET /api/cases/{id}/similar`.
2. `db.get(Case, id)`; нет → `{items:[], engine:"heuristic", error}` (`similar.py:35-40`).
3. `E.similar_cases(db, case)`:
   - Если ключ → эмбеддинги: target-вектор из `case_embeddings` (или строит лениво), косинус ко всем остальным (`intel_embeddings.py:181-235`).
   - Иначе → эвристика + зеркалирование в `CaseRelation` (`_persist_relations`, `intel_embeddings.py:333-349`).

### Техническая реализация
- API: `GET /api/cases/{case_id}/similar`.
- Ответ: `{items:[{case_id,title,category,risk_score,similarity,reason}], engine:"openai-embeddings"|"heuristic"}`.
- БД: `cases`, `case_embeddings` (чтение+ленивая запись target), `case_entities`, `videos`, `case_relations` (запись эвристики).
- Интеграции: OpenAI Embeddings (`text-embedding-3-small` по умолчанию, `openai_llm.py:24`) + бюджет.

### Sequence Diagram
Клиент → GET /cases/{id}/similar → db.get(Case) → similar_cases → [openai_llm.embed → OpenAI → cosine] | heuristic(Jaccard) → Postgres(case_embeddings/case_relations) → {items, engine}.

### Состояния
Начальное: case_id. Промежуточное: попытка эмбеддингов → откат на эвристику. Конечное: engine=openai-embeddings | heuristic.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Дело не найдено | id неверен | items=[], heuristic, error (200) | валидный id |
| Нет ключа OpenAI | gating | эвристика (200) | задать ключ |
| Embed сбой/пусто | сеть/бюджет | откат на эвристику (`intel_embeddings.py:362-363`) | — |
| Внутренняя ошибка | исключение | items=[], heuristic, error (200) | повтор |

### Права доступа
Как п.1.

### Edge Cases
Нет вектора target → строится лениво и коммитится (`intel_embeddings.py:185-201`); один кейс в базе → нет «других» → пустой результат; коммит target-вектора в рамках GET (read-with-side-effect, `intel_embeddings.py:197-201`).

### Пример
`GET /cases/CASE-1/similar` (ключ, эмбеддинги построены) → `{items:[{case_id:"CASE-7",title:"...",category:"Investment Fraud",risk_score:88,similarity:0.91,reason:"Семантическое сходство 91% — та же категория «Investment Fraud»."}], engine:"openai-embeddings"}`.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Открывает дело | similar_cases | топ-6 |
| 2 | — | cosine/heuristic | reason+similarity |

---

## 16. POST /similar/rebuild — пересборка эмбеддингов

### Общая информация
- Название: (Пере)сборка эмбеддингов всех дел.
- Назначение: построить/обновить векторы `case_embeddings` для всех дел.
- Для кого: admin/аналитик (служебная операция).
- Где: `backend/app/routers/similar.py:47-79`; `intel_embeddings.build_embeddings` (`intel_embeddings.py:116-170`).

### Бизнес-логика
[ФАКТ] Строит OpenAI-эмбеддинги для дел без вектора (или всех при `force=true`), батчами по 64 (`intel_embeddings.py:140-159`). Без ключа — no-op (engine=heuristic). Обеспечивает работу семантического поиска.

### Пошаговый сценарий
1. `POST /api/similar/rebuild?force=true|false`.
2. `E.build_embeddings(db, force)`: если нет ключа → `{engine:"heuristic", built:0, skipped:0, fallback}` + пояснение (`similar.py:59-64`).
3. Иначе: грузит все `Case`, существующие `CaseEmbedding`, формирует pending → `build_document` → `openai_llm.embed(docs)` → сохраняет vector/model/dim, commit (`intel_embeddings.py:125-164`).

### Техническая реализация
- API: `POST /api/similar/rebuild`. Query: `force: bool=false`.
- Ответ: `{engine, built, skipped, mode, message}`.
- БД: `cases` (чтение), `case_embeddings` (upsert), commit.
- Интеграции: OpenAI Embeddings + бюджет (`openai_llm.embed`, `openai_llm.py:225-246`).
- Очереди: нет Celery — синхронная операция в request-потоке. [ПРЕДПОЛОЖЕНИЕ] при большом числе дел может быть долгим.

### Sequence Diagram
Клиент → POST /similar/rebuild?force → build_embeddings → db.query(Case/CaseEmbedding) → openai_llm.embed(batch 64) → OpenAI → upsert case_embeddings → commit → {engine, built, skipped}.

### Состояния
Начальное: запрос. Промежуточное: батчи эмбеддингов. Конечное: engine=openai-embeddings (built/skipped) | heuristic (no-op).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Нет ключа OpenAI | gating | no-op, heuristic, пояснение (200) | задать ключ |
| Embed-батч пуст | бюджет/сеть | прерывает build (break), частичный результат (200) | повтор |
| Commit ошибка | БД | rollback + лог (`intel_embeddings.py:162-164`) | проверить БД |
| Исключение | внутренняя | heuristic, built=0, message (200) | повтор |

### Права доступа
Как п.1. [ПРЕДПОЛОЖЕНИЕ] служебная/админская по смыслу, но в коде нет ролевого ограничения.

### Edge Cases
Все эмбеддинги есть и `force=false` → built=0, skipped=N (`intel_embeddings.py:135-136`); бюджет исчерпан → embed вернёт fallback → break; конкурентные rebuild — возможны гонки на upsert (нет блокировки).

### Пример
`POST /similar/rebuild?force=true` (ключ, 50 дел) → `{engine:"openai-embeddings", built:50, skipped:0, mode:"real", message:"Эмбеддинги обновлены: построено 50, пропущено 0."}`. Без ключа → `{engine:"heuristic", built:0, ..., message:"Ключ OpenAI не задан…"}`.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Запуск пересборки | build_document+embed | векторы |
| 2 | — | upsert+commit | case_embeddings обновлены |

---

## 17. GET /system/llm-usage — расход токенов OpenAI

### Общая информация
- Название: Использование LLM-бюджета.
- Назначение: показать расход токенов OpenAI за сегодня и дневной лимит.
- Для кого: admin/devops.
- Где: `backend/app/routers/system.py:55-68`; `llm_budget.tokens_today` (`llm_budget.py:102-109`).

### Бизнес-логика
[ФАКТ] Возвращает токены за сегодня (из Redis), дневной бюджет (`settings.openai_daily_token_budget`), остаток, % и статус кэша. Контроль затрат на OpenAI.

### Пошаговый сценарий
1. `GET /api/system/llm-usage`.
2. `llm_budget.tokens_today()` (Redis-ключ `llm:tokens:YYYYMMDD`, `llm_budget.py:71`).
3. Считает remaining/used_pct, статус кэша `redis|disabled`.

### Техническая реализация
- API: `GET /api/system/llm-usage`. Тело: нет.
- Ответ: `{tokens_today, daily_budget, remaining, used_pct, cache}`.
- БД: нет (Redis). Интеграции: Redis (`llm_budget._r`).
- Учёт пополняется из `openai_llm.chat`/`embed` через `budget_add` (`openai_llm.py:107`, `openai_llm.py:239`).

### Sequence Diagram
Клиент → GET /system/llm-usage → llm_budget.tokens_today → Redis → {tokens_today, daily_budget, remaining, used_pct, cache}.

### Состояния
Начальное: запрос. Конечное: метрика (200).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Redis недоступен | нет соединения | tokens_today=0, cache="disabled" (200) | поднять Redis |
| budget=0 | конфиг | used_pct=0 (защита деления, `system.py:66`) | задать бюджет |

### Права доступа
Как п.1 (нет ролевого Depends). [ПРЕДПОЛОЖЕНИЕ] по смыслу admin/devops-эндпоинт.

### Edge Cases
Redis down → всё 0/disabled, без ошибки (`llm_budget.py:104-109`); счётчик с TTL 48ч (`llm_budget.py:84`); токены Anthropic здесь НЕ учитываются (только OpenAI `budget_add`).

### Пример
`GET /system/llm-usage` → `{"tokens_today":154200,"daily_budget":1000000,"remaining":845800,"used_pct":15.4,"cache":"redis"}`.

### Таблица
| Этап | Пользователь | Система | Результат |
|---|---|---|---|
| 1 | Запрос usage | tokens_today | метрика расхода |

---

## Сквозные замечания по домену

- [ФАКТ] Два провайдера разнесены: OpenAI (`openai_llm`) обслуживает investigator/analyst/classify/translate/case-intel/similar; Anthropic Claude (`llm`) — только `copilot/v2`. Бюджет/usage (`/system/llm-usage`) учитывает токены лишь OpenAI (`llm_budget.budget_add` вызывается только в `openai_llm`, не в `llm.py`).
- [ФАКТ] Capability-gating единообразен: `openai_llm.available()` (ключ + пакет `openai`, `openai_llm.py:28-29`) и `llm.mode()` (пакет `anthropic` + `ANTHROPIC_API_KEY`, `llm.py:64-70`). Все эндпоинты, кроме `/copilot` (v1), имеют try/except и возвращают HTTP 200 с `mode`-полем.
- [ПРЕДПОЛОЖЕНИЕ] `/copilot` (v1, `copilot.py`) — единственный без глобального try/except и с потенциальными багами (`video.campaign_id` при `video=None`, приоритет `and/or` в `copilot.py:49`); может вернуть 500.
- [ФАКТ] Безопасность токенов/кэш: Redis-кэш дедуплицирует одинаковые OpenAI-запросы (`openai_llm.py:78-81`), дневной лимит и RPM защищают от перерасхода (`llm_budget.py:65-99`); при недоступности Redis всё деградирует мягко.
- [ФАКТ] Права доступа: ни один эндпоинт домена не объявляет ролевой `Depends`; контроль возможен только через опциональное middleware `AUTH_ENABLED`/`AuditMiddleware`/`register_rate_limiting` (`main.py:198-216`). [ПРЕДПОЛОЖЕНИЕ] в dev-режиме (`AUTH_ENABLED=false`) действует синтетический admin — доступ открыт всем ролям.
- [ФАКТ] Таблицы домена: `case_embeddings` (`models_intel.py:18-35`, один вектор на дело, JSON, косинус в Python) и `cases` (источник evidence для всех LLM-эндпоинтов). `case_embeddings` пишется в `/similar/rebuild` и лениво в `GET /cases/{id}/similar`.

Релевантные файлы: `/var/www/ai-media-watch/backend/app/routers/ai.py`, `/var/www/ai-media-watch/backend/app/routers/analyst.py`, `/var/www/ai-media-watch/backend/app/routers/classify.py`, `/var/www/ai-media-watch/backend/app/routers/copilot.py`, `/var/www/ai-media-watch/backend/app/routers/copilot_v2.py`, `/var/www/ai-media-watch/backend/app/routers/case_intel.py`, `/var/www/ai-media-watch/backend/app/routers/similar.py`, `/var/www/ai-media-watch/backend/app/routers/system.py`, `/var/www/ai-media-watch/backend/app/providers/openai_llm.py`, `/var/www/ai-media-watch/backend/app/providers/llm.py`, `/var/www/ai-media-watch/backend/app/llm_budget.py`, `/var/www/ai-media-watch/backend/app/ai_intel.py`, `/var/www/ai-media-watch/backend/app/copilot_rag.py`, `/var/www/ai-media-watch/backend/app/intel_embeddings.py`, `/var/www/ai-media-watch/backend/app/models_intel.py`, `/var/www/ai-media-watch/frontend/app/copilot/page.tsx`.


---

## Домен: Сущности, обогащение, мошеннические сети, граф связей, IOC

Домен охватывает разведку по внеплатформенным идентификаторам (Telegram-каналы, сайты, криптокошельки, телефоны, email), их внешнее обогащение, выявление мошеннических сетей и операторов, граф связей (Postgres + опциональный Neo4j), графовую аналитику (кратчайший путь, сообщества, центральность, кластеры), экспорт индикаторов компрометации (IOC), импорт списков наблюдения, мониторы сущностей и каталог паттернов обнаружения.

Общие архитектурные [ФАКТ]ы, действующие на весь домен:
- Все роутеры монтируются с префиксом `/api` (`main.py:244`, `main.py:250`). Ниже пути указываю без `/api` так, как они объявлены в роутерах.
- Порядок монтирования: `intel_ops` подключается раньше `networks`, чтобы статический `/networks/auto` имел приоритет над `/networks/{network_id}` (`main.py:77-80`).
- Ни один endpoint домена НЕ использует `require_role`/`get_current_user` (в прочитанных роутерах нет зависимостей авторизации). При `AUTH_ENABLED=false` (дефолт, `config.py:28`, `security/__init__.py:24`) весь доступ идёт под синтетическим admin (`security/auth.py:33-40`). [ФАКТ] Даже при `AUTH_ENABLED=true` эти endpoint остаются открытыми, так как роутеры не объявляют ролевых зависимостей [ПРЕДПОЛОЖЕНИЕ: это пробел в авторизации домена].
- Capability-gating: реальное обогащение (`app.enrichment`) и графовая аналитика (`app.graph_intel`) имеют реальные бэкенды при наличии ключей/модулей и детерминированные/in-memory фолбэки иначе; ошибки никогда не дают 500.

---

## 1. GET /entities — список сущностей

### Общая информация
- Название: Разведка по сущностям (список).
- Назначение: каталог всех внеплатформенных идентификаторов с риском и числом связанных кейсов.
- Для кого: аналитик/следователь (роль формально не проверяется).
- Где расположен: `backend/app/routers/entities.py:79-104`; страница `frontend/app/entities/page.tsx`.

### Бизнес-логика
Решает задачу обзора и фильтрации IOC-сущностей. Используется как точка входа в разведку: аналитик ищет кошелёк/канал/домен, оценивает риск и переходит к деталям. Поддерживает процесс приоритизации (сортировка по риску desc, `entities.py:90`).

### Пошаговый сценарий
1. Пользователь открывает `/entities`. Frontend (`entities/page.tsx:30-31`) формирует путь `/entities?type=&q=` и через `useApi` шлёт GET.
2. Опционально выбирает тип (telegram/website/wallet/phone/email) или вводит строку поиска. Состояние `type`/`q` (`page.tsx:28-29`) меняет path → новый запрос.
3. Backend (`entities.py:85-89`) строит запрос `db.query(Entity)`, фильтрует по `type` (равенство) и по `q` (`ilike %q%` по `Entity.value`).
4. Сортирует по `Entity.risk` desc (`:90`), затем считает агрегаты `counts` по типам через полный проход `db.query(Entity).all()` (`:91-93`).
5. Для каждой строки считает `linked_cases` отдельным `count()` по `CaseEntity` (`:96`) — N+1-запрос.
6. Возвращает `{items, counts}`; фронт рисует таблицу и счётчики на чипах фильтров (`page.tsx:41`).

### Техническая реализация
- API: `GET /api/entities`. Query: `type?: str`, `q?: str`. Тела запроса нет.
- Ответ: `{"items":[{id,type,value,risk,first_seen,last_seen,linked_cases}], "counts":{type:int}}` (`entities.py:97-104`).
- Валидации: отсутствуют (нет Pydantic-модели query). `type` сравнивается напрямую, без enum-проверки.
- Бизнес-правила: сортировка по риску; `counts` считается по всей таблице независимо от фильтра.
- БД: `entities`, `case_entities`.
- Очереди/события/интеграции: нет.

### Sequence Diagram
Пользователь -> страница /entities -> useApi(GET /entities?type&q) -> entities.list_entities -> query(Entity)+filter+order_by + per-row count(CaseEntity) -> Postgres (entities, case_entities) -> {items,counts} -> таблица + чипы-счётчики.

### Состояния
- Начальное: `type=""`, `q=""`, `loading=true`.
- Промежуточные: применён фильтр/поиск → повторный запрос.
- Конечное: таблица строк, либо `EmptyState "Сущности не найдены"` (`page.tsx:107`), либо `ErrorState`.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| Пустой список | Нет сущностей/фильтр не совпал | `items:[]`, EmptyState | Снять фильтр/сбросить `q` |
| Ошибка БД | Недоступен Postgres | FastAPI 500; фронт показывает ErrorState | Восстановить БД |
| Невалидный `type` | Произвольная строка | Не падает, вернёт пустой список (нет совпадений) | Использовать корректный тип |

### Права доступа
admin/analyst/viewer — фактически открыто (нет зависимости). В dev-режиме — синтетический admin.

### Edge Cases
- Пустые данные: `items:[]`, `counts:{}`.
- Некорректный `q`: `ilike` безопасен (SQLAlchemy параметризует), спецсимволы `%`/`_` интерпретируются как wildcard [ПРЕДПОЛОЖЕНИЕ].
- Производительность: N+1 по `linked_cases` + полный второй проход для `counts` — деградация на большом числе сущностей [ПРЕДПОЛОЖЕНИЕ].
- Деградация при отсутствии ключей: не применимо — чистый Postgres-запрос.

### Пример
GET `/api/entities?type=wallet&q=bc1`. Ответ: `items:[{id:"ent9",type:"wallet",value:"bc1q...",risk:88.0,linked_cases:3,...}]`, `counts:{"wallet":12,"telegram":7,...}`. На UI: чип «Кошелёк (12)», строка с RiskPill 88.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| Открытие | Заходит на /entities | GET /entities | Таблица всех сущностей |
| Фильтр | Жмёт «Кошелёк» | filter type=wallet | Только кошельки |
| Поиск | Вводит «bc1» | ilike %bc1% | Совпавшие значения |

---

## 2. GET /entities/{entity_id} — карточка сущности

### Общая информация
- Название: Карточка сущности с обогащением, связями и хронологией.
- Назначение: полный профиль идентификатора: риск, связанные кейсы/аккаунты, mock-обогащение, таймлайн.
- Для кого: аналитик.
- Где: `entities.py:107-154`; `frontend/app/entities/[id]/page.tsx`.

### Бизнес-логика
Углублённое расследование одного IOC: где встречался, через какие кейсы связан с аккаунтами, какие внешние «разведданные» (mock) о нём есть. Поддерживает построение мини-графа связей (entity в центре, кейсы слева, аккаунты справа — `[id]/page.tsx:28-108`) и постановку на мониторинг.

### Пошаговый сценарий
1. Пользователь переходит по ссылке из списка → `/entities/{id}`. Frontend `useApi('/entities/{id}')` (`[id]/page.tsx:112`).
2. Backend `db.get(Entity, id)`; если None → `HTTPException(404, "Entity not found")` (`entities.py:109-111`).
3. Находит `CaseEntity` по `entity_id`, собирает `case_ids`, грузит `Case` (`:113-115`).
4. По каждому кейсу берёт `Video` (`db.get`), собирает `account_ids`, формирует `linked_cases` и `timeline` (`:120-134`).
5. Грузит `Account` по `account_ids` (`:136`), сортирует timeline по дате (`:137`).
6. Вызывает `enrich(ent)` — детерминированный mock по типу сущности (`entities.py:19-76`) — НЕ реальное обогащение.
7. Возвращает профиль; фронт строит мини-граф (`buildGraph`), карточки кейсов/аккаунтов/обогащения/хронологии.
8. Кнопка «Следить за сущностью» → `apiPost('/monitors',{entity_id})` (`[id]/page.tsx:117-128`) — см. раздел Мониторы.

### Техническая реализация
- API: `GET /api/entities/{entity_id}`.
- Ответ (`entities.py:139-154`): `{id,type,value,risk,first_seen,last_seen,notes,enrichment:{kind,fields},linked_cases:[...],linked_accounts:[...],timeline:[...]}`.
- `enrich()` детерминирована через SHA256-хеш значения (`entities.py:15-16`): для wallet — chain/balance/transactions/illicit exposure/cluster; telegram — subscribers/messages/admins; website — domain age/registrar/SSL/hosting country; phone — line type/carrier/spam; email — provider/breach/aliases. [ФАКТ] Это псевдо-разведка из хеша, не сеть.
- БД: `entities`, `case_entities`, `cases`, `videos`, `accounts`.
- Интеграции: нет (mock-обогащение). Реальное обогащение — отдельный домен `/enrichment/*` (см. ниже).

### Sequence Diagram
Пользователь -> /entities/{id} -> useApi -> entity_detail -> get(Entity) -> [404 если нет] -> CaseEntity->Case->Video->Account + enrich(hash) -> Postgres -> профиль -> карточки + ReactFlow мини-граф.

### Состояния
- Начальное: loading (Skeleton, `[id]/page.tsx:132`).
- Промежуточные: данные есть, граф строится в `useMemo`; `following`/`followBusy` для кнопки мониторинга.
- Конечное: профиль отрисован; либо ErrorState; либо 404.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| 404 Entity not found | Нет сущности с id | HTTPException 404 | Проверить id |
| Граф пуст | Нет связанных кейсов/аккаунтов | «Нет связанных объектов» (`[id]/page.tsx:216`) | Норма |
| Сбой мониторинга | Ошибка POST /monitors | catch тихо игнорируется, кнопка доступна (`:123-124`) | Повторить |
| Отсутствует Video/Account | Битые FK | поля `platform/views` пусты (`entities.py:130`) | Перепроверить данные |

### Права доступа
Открыто; синтетический admin в dev.

### Edge Cases
- Пустое обогащение: для неизвестного типа `enrich` вернёт `{kind:"Intelligence",fields:{}}` (`entities.py:76`); фронт скрывает блок (`[id]/page.tsx:265`).
- Сущность без кейсов: `linked_cases:[]`, timeline пуст.
- Дубликат мониторинга: бэкенд позволяет создать повторный монитор (нет уникального ограничения) [ФАКТ — `intel_ops.create_monitor` не проверяет существование].
- Деградация: mock-обогащение всегда доступно (детерминированное), от ключей не зависит.

### Пример
GET `/api/entities/ent9` (wallet `bc1q...`): enrichment `{kind:"On-chain analytics",fields:{Chain:"Bitcoin",Balance:"312.84 BTC","Illicit exposure":"61%",Cluster:"Scam cluster #42"}}`, linked_cases: 3 кейса, linked_accounts: 2. UI: мини-граф из 6 узлов, блок «Внешнее обогащение».

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Открытие | Клик по значению | get(Entity)+связи+enrich | Профиль |
| Граф | Просмотр | buildGraph(linked) | Мини-граф |
| Мониторинг | «Следить» | POST /monitors | «Отслеживается» |

---

## 3. POST /enrichment/{entity_id}/refresh — реальное обогащение

### Общая информация
- Название: Принудительное реальное обогащение сущности.
- Назначение: запустить реальный внешний резолвер (домен/кошелёк/Telegram), сохранить результат в историю.
- Для кого: аналитик.
- Где: `backend/app/routers/enrichment.py:39-69`; диспетчер `backend/app/enrichment/__init__.py:26-55`. На страницах домена прямой кнопки не найдено [ПРЕДПОЛОЖЕНИЕ: вызывается из другого UI/скрипта]; карточка сущности использует mock-`enrich`, не этот endpoint.

### Бизнес-логика
Получает свежие данные из реальных источников: домены (WHOIS/RDAP/DNS/SSL — `enrichment/domains.py`), кошельки (Blockchair/blockchain.info/Etherscan/Tronscan — `enrichment/crypto.py`), Telegram (Telethon — `telegram_meta.py`). Результат кэшируется в `enrichment_history`, чтобы GET не бил по сети повторно. Capability-gated: без httpx/ключей/модулей возвращает `{"status":"unavailable",...}` (`crypto.py:70,131`; `domains.py:59`).

### Пошаговый сценарий
1. Клиент POST `/enrichment/{id}/refresh`.
2. Backend `db.get(Entity,id)`; None → 404 (`enrichment.py:41-43`).
3. `enrich_entity(ent.type, ent.value)` (`:46-48`) → диспетчер по типу: website/domain → `domains.enrich_domain`; wallet/crypto/address → `crypto.enrich_wallet`; telegram → `telegram_meta.enrich_channel` (`__init__.py:38-50`).
4. Любое исключение перехватывается → `{"status":"unavailable","reason":"error:...","kind":type}` (`enrichment.py:49-51`); 500 не возникает.
5. Определяет `source` (`result.source` | `result.kind` | type), создаёт `EnrichmentHistory(entity_id,kind,source,data=result)` (`:53-59`).
6. `db.add/commit/refresh`; при сбое записи — rollback и `{"persisted":false}` (`:60-67`).
7. Возвращает `{entity_id,result,persisted:true,history_id}` (`:69`).

### Техническая реализация
- API: `POST /api/enrichment/{entity_id}/refresh`. Тела нет.
- Ответ: `{entity_id, result:{status,...}, persisted:bool, history_id?}`.
- БД: `entities` (чтение), `enrichment_history` (запись; модель `models_enrich.py:EnrichmentHistory` — id,entity_id FK,kind,source,data JSON,created_at).
- Интеграции (capability-gated): httpx + Blockchair (без ключа), Etherscan (`ETHERSCAN_API_KEY`, `crypto.py:128-131`), Tronscan, blockchain.info; python-whois/dnspython/ssl для доменов; Telethon для Telegram. Таймаут через `ENRICH_TIMEOUT` (дефолт 12с, `__init__.py:23`).
- События: ActivityEvent не пишется [ФАКТ].

### Sequence Diagram
Клиент -> POST /enrichment/{id}/refresh -> get(Entity) -> enrich_entity(type,value) -> domains/crypto/telegram провайдер -> внешний API (или unavailable) -> EnrichmentHistory.add/commit -> Postgres -> {result,persisted}.

### Состояния
- Начальное: запрос принят.
- Промежуточные: вызов внешнего источника (real) ИЛИ немедленный unavailable (нет ключа/модуля).
- Конечное: persisted=true (записано) / persisted=false (сбой записи) / result.status=unavailable.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| 404 Entity not found | Нет сущности | HTTPException 404 | Проверить id |
| result unavailable | Нет ключа/модуля/сеть упала | 200 + `{status:unavailable,reason}` | Установить ключ/зависимость |
| persisted=false | Сбой записи в БД | 200 + rollback | Проверить миграцию `enrichment_history` |
| Любое исключение провайдера | Ошибка httpx/парсинга | перехват → unavailable | Логи `amw.enrichment` |

### Права доступа
Открыто; синтетический admin. [ПРЕДПОЛОЖЕНИЕ: запись-операция без авторизации — потенциальный риск abuse внешних API.]

### Edge Cases
- Пустое значение: `enrich_entity` сразу `unavailable: empty value` (`__init__.py:35-36`).
- Неподдерживаемый тип (phone/email): `unsupported type` (`__init__.py:55`) — реальные резолверы есть только для домена/кошелька/Telegram.
- Потеря сети: таймаут → unavailable, всё равно записывается в историю.
- Конкурентные refresh: каждый создаёт отдельную строку истории (версионирование), без блокировок.
- Деградация: полностью покрыта capability-gating; unavailable-результаты тоже кэшируются (`enrichment.py:8-10`).

### Пример
POST `/api/enrichment/ent9/refresh` для ETH-кошелька без `ETHERSCAN_API_KEY`: result `{status:"unavailable",reason:"ETHERSCAN_API_KEY not set",chain:"ethereum"}`, persisted=true, history_id=14.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Запуск | POST refresh | enrich_entity | result |
| Сохранение | — | EnrichmentHistory.add | persisted |
| Деградация | нет ключа | unavailable | кэш unavailable |

---

## 4. GET /enrichment/{entity_id} — история обогащения (кэш)

### Общая информация
- Название: Кэш/история обогащения.
- Назначение: вернуть последний и все исторические результаты без обращения к сети.
- Для кого: аналитик/интеграции.
- Где: `enrichment.py:72-94`.

### Бизнес-логика
Дёшево отдаёт ранее собранные данные обогащения (включая unavailable), позволяя смотреть динамику и не дёргать внешние API. Поддерживает версионирование результатов.

### Пошаговый сценарий
1. GET `/enrichment/{id}?limit=20`.
2. `db.get(Entity,id)`; None → 404 (`:74-76`).
3. Выбирает `EnrichmentHistory` по entity_id, сортировка `created_at` desc, лимит `clamp(limit,1..200)` (`:78-84`).
4. Сериализует строки (`_serialize`, `:28-36`); `latest = history[0]`.
5. Возвращает `{entity, latest, history, count}`.

### Техническая реализация
- API: `GET /api/enrichment/{entity_id}`. Query: `limit:int=20` (клампится 1..200, `:82`).
- Ответ: `{entity:{id,type,value,risk}, latest:{...}|null, history:[...], count}`.
- БД: `entities`, `enrichment_history`.

### Sequence Diagram
Клиент -> GET /enrichment/{id} -> get(Entity) -> query(EnrichmentHistory).order_by(created_at desc).limit -> Postgres -> {latest,history,count}.

### Состояния
- Начальное: запрос.
- Конечное: история (возможно пустая, latest=null).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| 404 | Нет сущности | HTTPException 404 | Проверить id |
| Пустая история | Refresh не запускался | `latest:null,count:0` | Запустить refresh |

### Права доступа
Открыто; синтетический admin.

### Edge Cases
- `limit` вне диапазона: клампится (`max(1,min(limit,200))`).
- Таблица не создана: упадёт на query [ПРЕДПОЛОЖЕНИЕ — `_ensure_tables` тут не вызывается, в отличие от мониторов].

### Пример
GET `/api/enrichment/ent9` → `{entity:{...},latest:{kind:"ethereum",source:"etherscan",data:{status:"unavailable"...}},count:3}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Просмотр | GET enrichment | query history | latest+history |

---

## 5. GET /networks — список мошеннических сетей

### Общая информация
- Название: Мошеннические сети (Fraud Networks).
- Назначение: представить Campaign как агрегированную «сеть» (стиль Palantir/i2) с метриками охвата и составом.
- Для кого: аналитик.
- Где: `backend/app/routers/networks.py:280-317`; страница `frontend/app/campaigns/page.tsx` (заголовок «Мошеннические сети», запрос `/networks`).

### Бизнес-логика
Каждая `Campaign` = мошенническая сеть. Агрегирует видео, аккаунты, кейсы, сущности (telegram/website/wallet/phone/email), оценивает охват. Поддерживает приоритизацию по риску (`Campaign.risk` desc, `:284`).

### Пошаговый сценарий
1. Открывается `/campaigns` (фронт `campaigns/page.tsx:32` запрашивает `/networks`).
2. Backend грузит все Campaign по риску desc.
3. Для каждой `_collect_campaign_data` (`networks.py:52-87`): videos по campaign_id → acc_ids → cases по video_ids → case_entities → entities.
4. `_summary` (`:110-136`): считает account/video/entity/case counts, разбивку сущностей по типам, охват `_estimated_reach` = max(сохранённый, сумма просмотров+подписчиков) (`:97-107`).
5. При ошибке на одной сети — добавляется «обнулённая» карточка, общий список не падает (`:290-314`).
6. Возвращает `{items:[summary]}`; фронт рисует карточки-сетки с RiskPill, разбивкой и охватом.

### Техническая реализация
- API: `GET /api/networks`.
- Ответ: `{items:[{id,name,category,risk,status,estimated_reach,first_seen,last_seen,account_count,video_count,entity_count,case_count,entity_counts,telegram_count,website_count,wallet_count,phone_count,email_count,explanation}]}`.
- БД: `campaigns`, `videos`, `accounts`, `cases`, `case_entities`, `entities`.
- Только чтение, не меняет таблицы (`:8`). Тексты на русском.

### Sequence Diagram
Пользователь -> /campaigns -> useApi(GET /networks) -> list_networks -> per Campaign: _collect_campaign_data + _summary -> Postgres -> {items} -> карточки сетей.

### Состояния
- Начальное: loading (CardSkeleton x6).
- Конечное: сетка карточек / EmptyState «Мошеннические сети не обнаружены» / ErrorState.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Сбой по 1 сети | Битые связи | fallback-карточка с нулями (`:291-314`) | Проверить данные |
| Глобальный сбой | Ошибка query Campaign | `{items:[],error:"Не удалось загрузить сети:..."}` (`:316-317`) | Восстановить БД |
| Пусто | Нет кампаний | items:[], EmptyState | Запустить детекцию |

### Права доступа
Открыто; синтетический admin.

### Edge Cases
- Кампания без видео: counts=0, охват = сохранённый estimated_reach.
- Дубли значений сущностей по типу: на уровне списка не дедуплицируются (в детали — да).
- Деградация: чистый Postgres, ключей не требует.

### Пример
GET `/api/networks` → `items:[{id:"camp_aviator",name:"Aviator VIP Signals",category:"Illegal Gambling",risk:91,estimated_reach:2400000,account_count:5,telegram_count:3,wallet_count:2,...}]`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Открытие | /campaigns | GET /networks | Карточки сетей |
| Клик | По карточке | переход /campaigns/{id} | Профиль сети |

---

## 6. GET /networks/{network_id} — профиль сети

### Общая информация
- Название: Полный профиль мошеннической сети.
- Назначение: развернутая карточка сети с аккаунтами, видео, сгруппированными сущностями, таймлайном эволюции и заключением.
- Для кого: аналитик.
- Где: `networks.py:320-435`; страница `frontend/app/campaigns/[id]/page.tsx` (запрос `/networks/{id}`).

### Бизнес-логика
Даёт следователю единое полотно по сети: кто (аккаунты), что распространяет (видео), куда сводит жертв (telegram/сайты/кошельки/телефоны/email), как эволюционировала (таймлайн: фиксация сети, первое видео, первые сущности каждого типа, признаки реферальной схемы, динамика роста, последняя активность — `_build_timeline`, `:139-263`), и русскоязычное «аналитическое заключение» (`_build_explanation`, `:266-277`).

### Пошаговый сценарий
1. `/campaigns/{id}` → фронт `useApi('/networks/{id}')` (`[id]/page.tsx:87`).
2. `db.get(Campaign,id)`; None → 404 «Сеть не найдена» (`:324-326`).
3. `_collect_campaign_data` собирает связанные сущности.
4. Группировка сущностей по типам с дедупликацией по значению (`:335-352`), сортировка по риску.
5. Формирует profile: метрики, accounts, videos (по дате desc), сгруппированные telegram/websites/wallets/phones/emails, timeline, explanation.
6. При ошибке (кроме 404) — возвращает «пустой» профиль с объяснением сбоя, статус 200 (`:414-434`).

### Техническая реализация
- API: `GET /api/networks/{network_id}`.
- Ответ: профиль (`:356-410`) с полями выше + `case_id` на каждом видео через `video_to_case`.
- `_estimated_reach` = max(stored, views+followers).
- Таймлайн: эвристики реферальной схемы (≥2 аккаунта + общий канал/кошелёк, `:205`), динамика роста (сравнение ранней/поздней фазы просмотров, `:223-246`).
- БД: те же таблицы, что и `/networks`. Только чтение.
- «ИИ-заключение» на UI помечено бейджем «ИИ» (`[id]/page.tsx:129`), но фактически это шаблонная строка `_build_explanation`, если `camp.explanation` пуст [ФАКТ].

### Sequence Diagram
Пользователь -> /campaigns/{id} -> useApi(GET /networks/{id}) -> network_detail -> get(Campaign)[404] -> _collect_campaign_data -> группировка+timeline+explanation -> Postgres -> profile -> карточки/таймлайн.

### Состояния
- Начальное: loading.
- Конечное: профиль / ErrorState / 404 / graceful-пустой профиль.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| 404 Сеть не найдена | Нет Campaign | HTTPException 404 | Проверить id |
| graceful-пустой профиль | Внутренний сбой сборки | 200 + explanation «Не удалось построить...» | Логи |
| Видео без кейса | Нет Case | UI «нет кейса» (`[id]/page.tsx:176`) | Норма |

### Права доступа
Открыто; синтетический admin.

### Edge Cases
- Пустая сеть: все списки пусты, timeline содержит хотя бы «Сеть зафиксирована»/«Последняя активность» при наличии first/last_seen.
- Дубли сущностей: дедуп по value внутри типа (`:340-342`).
- `publish_date=None`: сортировка с `datetime.min` (`:400`).
- Деградация: Postgres-only.

### Пример
GET `/api/networks/camp_aviator` → name «Aviator VIP Signals», 5 аккаунтов, 12 видео, wallets[3], telegram[3], timeline: «Первое видео сети», «Признаки реферальной схемы (5 аккаунтов → общие точки)», «Динамика роста сети: рост 220%».

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Открытие | Клик карточки | GET /networks/{id} | Профиль |
| Таймлайн | Скролл | _build_timeline | Хронология сети |

---

## 7. GET /networks/auto — авто-кластеры кейсов

### Общая информация
- Название: Авто-связанные сети (автокластеры).
- Назначение: автоматически найти группы кейсов, связанных общей сущностью или аккаунтом.
- Для кого: аналитик.
- Где: `backend/app/routers/intel_ops.py:72-171`; UI-блок `AutoNetworksCard` в `frontend/app/ops/page.tsx:324-419`.

### Бизнес-логика
Строит граф (узлы=кейсы, ребро если кейсы делят сущность/аккаунт), возвращает связные компоненты ≥2 кейсов как кластеры с общими сущностями/аккаунтами и средним риском. В отличие от Campaign-«сетей», это эмерджентные группы, не задаваемые вручную.

### Пошаговый сценарий
1. Фронт `useApi('/networks/auto')` (`ops/page.tsx:325`).
2. Ленивый импорт networkx; нет → `{clusters:[],note:"Библиотека графов недоступна"}` (`:77-80`).
3. Сбор: cases, video→account, case→entities, обратные индексы entity→cases / account→cases (`:83-111`).
4. Строит nx.Graph, добавляет рёбра внутри каждой группы общих сущностей/аккаунтов (`:113-120`).
5. `connected_components`, фильтр ≥2 кейсов; для каждого — shared_entities/shared_accounts (где пересечение с компонентой ≥2), risk_avg (`:132-165`).
6. Сортировка по (size, risk_avg) desc; `{clusters,count}`.

### Техническая реализация
- API: `GET /api/networks/auto`.
- Ответ: `{clusters:[{id:"cluster_N",size,cases:[...],shared_entities:[...],shared_accounts:[...],risk_avg}],count}`.
- БД: `cases`, `videos`, `case_entities`, `entities`, `accounts`.
- Интеграция: networkx (lazy, capability-gated).
- Все ошибки → graceful JSON, HTTP 200 (`:169-171`).

### Sequence Diagram
Пользователь -> /ops -> useApi(GET /networks/auto) -> auto_networks -> [networkx?] -> построение графа кейсов -> connected_components -> Postgres -> {clusters} -> карточки кластеров.

### Состояния
- Начальное: loading.
- Конечное: кластеры / EmptyState (с `note`) / ErrorState.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| networkx нет | Не установлен | `{clusters:[],note}` 200 | Установить networkx |
| Нет кейсов | Пустая БД | `{clusters:[],count:0}` | Запустить детекцию |
| Внутренний сбой | Любое исключение | `{clusters:[],error}` 200 | Логи `amw.intel_ops` |

### Права доступа
Открыто; синтетический admin.

### Edge Cases
- Изолированные кейсы (<2 в компоненте): отбрасываются (`:134`).
- Деградация без networkx: graceful note, UI показывает EmptyState с пояснением (`ops/page.tsx:346`).
- Производительность: попарные рёбра O(k²) внутри группы [ПРЕДПОЛОЖЕНИЕ].

### Пример
GET `/api/networks/auto` → `clusters:[{id:"cluster_1",size:4,cases:["c1","c2","c3","c4"],shared_entities:["bc1q...","t.me/vipsignals"],shared_accounts:["aviator_pro"],risk_avg:88.5}]`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Просмотр | /ops | GET /networks/auto | Кластеры кейсов |
| Деградация | нет networkx | note | EmptyState |

---

## 8. GET /campaigns — список кампаний

### Общая информация
- Название: Кампании (агрегаты).
- Назначение: лёгкий список кампаний с агрегатами (video/account/entity count).
- Для кого: аналитик/интеграции.
- Где: `backend/app/routers/campaigns.py:30-33`. Прямой страницы домена нет — UI «Мошеннические сети» использует `/networks`; этот endpoint — более «сырой» аналог.

### Бизнес-логика
Базовый агрегат по кампаниям без таймлайна/группировки сущностей. Дублирует часть логики `/networks`, но проще.

### Пошаговый сценарий
1. GET `/campaigns`.
2. `db.query(Campaign).order_by(risk desc)`.
3. Для каждой `_aggregate` (`:13-27`): videos, acc_ids, cases, ent_ids; counts.
4. `{items:[aggregate]}`.

### Техническая реализация
- API: `GET /api/campaigns`.
- Ответ: `{items:[{id,name,category,risk,estimated_reach,status,first_seen,last_seen,explanation,video_count,account_count,entity_count}]}`.
- БД: `campaigns`, `videos`, `cases`, `case_entities`.
- Отличие от networks: `first_seen.isoformat()` вызывается напрямую (`:24`) — упадёт, если None [ФАКТ — нет `_iso`-обёртки].

### Sequence Diagram
Клиент -> GET /campaigns -> list_campaigns -> per Campaign _aggregate -> Postgres -> {items}.

### Состояния: начальное запрос → конечное список.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| 500 на None дате | first_seen/last_seen NULL | AttributeError → 500 | Гарантировать даты / обернуть |
| Пусто | Нет кампаний | items:[] | — |

### Права доступа: открыто; синтетический admin.

### Edge Cases: кампания без видео → counts 0. Деградации по ключам нет.

### Пример
GET `/api/campaigns` → `items:[{id:"camp_aviator",name:"Aviator VIP Signals",video_count:12,account_count:5,entity_count:9,risk:91}]`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Запрос | GET /campaigns | агрегаты | Список кампаний |

---

## 9. GET /campaigns/{campaign_id} — деталь кампании

### Общая информация
- Название: Деталь кампании (сырой агрегат + связанные объекты).
- Назначение: расширенный агрегат с массивами videos/accounts/entities.
- Где: `campaigns.py:36-77`. UI домена для этого пути нет (используется `/networks/{id}`).

### Бизнес-логика
Возвращает базовый агрегат + полные списки видео/аккаунтов/сущностей. Технический/интеграционный endpoint.

### Пошаговый сценарий
1. GET `/campaigns/{id}`.
2. `db.get(Campaign,id)`; None → 404 «Campaign not found» (`:39-40`).
3. `_aggregate` + повторные выборки videos/accounts/entities, `video_to_case` (`:42-53`).
4. Дополняет base videos/accounts/entities и возвращает.

### Техническая реализация
- API: `GET /api/campaigns/{campaign_id}`.
- Ответ: base + `videos:[...]`, `accounts:[...]`, `entities:[{id,type,value,risk,first_seen,last_seen}]`.
- БД: те же. `publish_date.isoformat()` без None-защиты (`:59`).

### Sequence Diagram
Клиент -> GET /campaigns/{id} -> get(Campaign)[404] -> _aggregate + videos/accounts/entities -> Postgres -> деталь.

### Состояния: начальное → деталь/404.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| 404 | Нет кампании | HTTPException 404 | id |
| 500 на None дате | NULL publish/first/last | AttributeError | Защитить даты |

### Права доступа: открыто.

### Edge Cases: дубли сущностей не дедуплицируются (в отличие от `/networks/{id}`). Без деградаций по ключам.

### Пример
GET `/api/campaigns/camp_aviator` → base + videos[12] + accounts[5] + entities[9].

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Запрос | GET /campaigns/{id} | агрегат+связи | Деталь |

---

## 10. GET /graph — граф связей расследования

### Общая информация
- Название: Граф связей (Postgres-derived, Neo4j-synced).
- Назначение: визуальный граф account/video/case/entity для интерактивного расследования.
- Для кого: аналитик.
- Где: `backend/app/routers/graph.py:14-25`; builder `backend/app/graph_builder.py`; страница `frontend/app/graph/page.tsx`.

### Бизнес-логика
Строит узлы/рёбра из реляционных данных: account→video («posted»), video→case («generated»), case→entity («references») (`graph_builder.py:48-68`). Postgres — источник истины; флаг `neo4j_synced` показывает, синхронизирован ли Neo4j (`graph.py:24`). UI даёт фильтры по типам, поиск, фокус-подсветку соседей.

### Пошаговый сценарий
1. `/graph` (опционально `?case=ID`). Фронт: `limit=60`, либо `limit=1&case_id` если задан кейс (`graph/page.tsx:405-406`).
2. Backend `build_graph(limit,db,case_id)`: выбирает cases по risk desc (фильтр по case_id если задан), для каждого добавляет узлы/рёбра, дедуп рёбер (`graph_builder.py:30-37,44-68`).
3. Возвращает `{nodes,edges,neo4j_synced}` (`graph.py:21-25`); `is_available()` проверяет коннект к Neo4j (`neo4j_client.py:44-51`).
4. Фронт раскладывает: account/video/case — колонки, telegram/website/wallet/phone/email — радиальное кольцо (`layout`, `:70-116`); фильтры по типам, поиск с fitView, клик → фокус на узле и соседях.

### Техническая реализация
- API: `GET /api/graph`. Query: `limit:int=60 (1..400)`, `case_id?:str`.
- Ответ: `{nodes:[GraphNode{id,type,label,risk,meta}], edges:[GraphEdge{id,source,target,label}], neo4j_synced:bool}` (schemas `GraphNode`/`GraphEdge`).
- БД: `cases`, `videos`, `accounts`, `case_entities`, `entities`.
- Neo4j: опционально; при старте приложения `build_graph(limit=400)` + `sync_graph` (`main.py:140-147`); `sync_graph` делает `MATCH (n:AMW) DETACH DELETE` и пересоздаёт (`neo4j_client.py:54-83`). Best-effort, при недоступности False.

### Sequence Diagram
Пользователь -> /graph -> useApi(GET /graph?limit&case_id) -> build_graph -> Postgres (cases/videos/accounts/entities) + is_available(Neo4j) -> {nodes,edges,neo4j_synced} -> ReactFlow (колонки+кольцо).

### Состояния
- Начальное: loading (Skeleton).
- Промежуточные: фильтры типов, фокус-узел, поисковый запрос.
- Конечное: граф / EmptyState «Нет данных для графа» / ErrorState. Бейдж Neo4j «синхронизирован»/«резервный режим» (`graph/page.tsx:429-433`).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Neo4j недоступен | БД не поднята | neo4j_synced=false, граф из Postgres | Поднять Neo4j (не критично) |
| Пустой граф | Нет кейсов | EmptyState | Сбор данных |
| limit вне 1..400 | Query | FastAPI 422 (Query ge/le) | Корректный limit |
| Video/Account None | Битый FK | узлы account/video не добавляются | Проверить данные |

### Права доступа: открыто; синтетический admin.

### Edge Cases
- `case_id` без совпадений: пустой граф.
- Дубли рёбер: устраняются `edge_seen` (`graph_builder.py:31-34`).
- Деградация Neo4j: полностью graceful — граф всегда строится из Postgres.
- Производительность: limit ограничивает число кейсов (≤400).

### Пример
GET `/api/graph?limit=60` → 60 кейсов + связанные узлы; neo4j_synced=true. UI: 3 колонки (аккаунты/видео/кейсы) + кольцо сущностей; клик по аккаунту подсвечивает его соседей.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Открытие | /graph | build_graph | Граф |
| Фильтр | Toggle типа | client-side | Скрытие узлов |
| Фокус | Клик узла | adjacency | Подсветка соседей |

---

## 11. GET /graph/shortest-path — кратчайший путь

### Общая информация
- Название: Кратчайший путь между узлами типизированного графа.
- Назначение: показать связь между двумя сущностями (например Account↔Wallet).
- Где: `backend/app/routers/graph_intel.py:34-48`; логика `backend/app/graph_intel.py:350-438`.

### Бизнес-логика
Находит цепочку связей между двумя объектами расследования. Сначала Neo4j `shortestPath` (`graph_intel.py:371-400`), иначе networkx BFS по in-memory проекции из Postgres (`:403-438`). Оба бэкенда реальные.

### Пошаговый сценарий
1. GET `/graph/shortest-path?source=Account:acc1&target=Wallet:ent9`.
2. `shortest_path(source,target,db)` (`graph_intel.py:350`). Пустые → `{status:error}` (`:358-360`).
3. Пробует Neo4j (если доступен и GI-граф построен) — `MATCH p=shortestPath((a)-[*..15]-(b))` (`:380-387`).
4. Иначе проецирует Postgres `_project_from_postgres` → networkx, `nx.shortest_path` (`:403-438`).
5. Router: исключение → 503 JSON; `status:disabled` → 503 через `_maybe_503` (`graph_intel.py:27-31,40-48`).

### Техническая реализация
- API: `GET /api/graph/shortest-path`. Query: `source` (обяз.), `target` (обяз.).
- Ответ: `{status,found,path:[{id,label,name,risk}],length,engine:"neo4j"|"networkx",reason?}`.
- Интеграции: Neo4j (опц., GDS не нужен для shortestPath) → networkx (always). Capability-gating через `record`.
- Ключи узлов: формат `Label:id` (Account/Wallet/Phone/Domain/Email/Channel/Campaign/Video/Case/Person), маппинг типов `_ENTITY_TYPE_TO_LABEL` (`graph_intel.py:64-73`).

### Sequence Diagram
Клиент -> GET /graph/shortest-path?source&target -> shortest_path -> [Neo4j shortestPath ИЛИ networkx BFS over _project_from_postgres] -> {found,path,engine}.

### Состояния
- Начальное: запрос.
- Промежуточные: попытка Neo4j → фолбэк networkx.
- Конечное: found=true (path) / found=false (нет пути или узла) / disabled (нет networkx) → 503.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| 503 disabled | networkx нет + Neo4j нет | JSONResponse 503 (`:44-47`) | Установить networkx |
| found=false (no path) | Нет связи | 200, path:[] | Норма |
| found=false (узел отсутствует) | Неверный ключ | 200, reason «not present» (`:419-422`) | Проверить формат Label:id |
| Исключение | Сбой | 503 JSON | Логи |

### Права доступа: открыто; синтетический admin.

### Edge Cases
- Узел не в графе: found=false с reason.
- Источник=цель: nx вернёт путь длины 0.
- Деградация: Neo4j отсутствует → networkx (помечается engine="networkx", `record fallback`).

### Пример
GET `/api/graph/shortest-path?source=Account:acc1&target=Wallet:ent9` → `{status:ok,found:true,engine:"networkx",length:3,path:[Account:acc1,Case:c1,Wallet:ent9...]}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Запрос | source/target | Neo4j→nx | Путь/нет пути |

---

## 12. GET /graph/communities — сообщества (Louvain)

### Общая информация
- Название: Детекция сообществ.
- Назначение: разбить граф на кластеры-сообщества (координация).
- Где: `graph_intel.py(router):51-61`; логика `graph_intel.py:444-548`.

### Бизнес-логика
Сообщества = плотно связанные группы узлов (потенциальные сети). Neo4j GDS Louvain → python-louvain over networkx → connected-components fallback (`:507-548`). Все варианты реальные.

### Пошаговый сценарий
1. GET `/graph/communities`.
2. `communities(db)` пробует `_neo4j_louvain` (GDS project + `gds.louvain.stream`, `:458-505`).
3. Иначе `_nx_communities`: проекция Postgres → networkx → `_louvain_partition` (python-louvain) или components (`:508-548`).
4. Router 503, если status=disabled (нет networkx).

### Техническая реализация
- API: `GET /api/graph/communities`. Query: нет.
- Ответ: `{status,engine:"neo4j-gds"|"networkx-louvain"|"networkx-components",count,communities:[{id,size,members:[{id,label,name,risk}]}]}`.
- Интеграции: Neo4j GDS (опц.), python-louvain (опц.), networkx (always).

### Sequence Diagram
Клиент -> GET /graph/communities -> communities -> [GDS Louvain ИЛИ python-louvain ИЛИ components] -> {communities,engine}.

### Состояния: начальное → engine выбран → список сообществ / disabled 503.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| 503 disabled | networkx нет | 503 JSON | Установить networkx |
| GDS недоступен | Нет плагина | фолбэк на networkx-louvain/components | Установить GDS (опц.) |
| Пустой граф | Нет узлов | communities:[] | Сбор |

### Права доступа: открыто.

### Edge Cases: пустой граф → `{}`/[]; нет python-louvain → connected-components (engine помечается). Деградация многоступенчатая.

### Пример
GET `/api/graph/communities` → `{engine:"networkx-louvain",count:3,communities:[{id:0,size:14,members:[...]}]}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Запрос | GET communities | Louvain/components | Сообщества |

---

## 13. GET /graph/centrality — центральность (PageRank)

### Общая информация
- Название: Ранжирование узлов по важности.
- Назначение: выявить ключевые узлы (хабы) сети.
- Где: `graph_intel.py(router):64-77`; логика `graph_intel.py:569-660`.

### Бизнес-логика
PageRank выделяет наиболее «влиятельные» узлы (общий кошелёк/канал, центральный аккаунт). Neo4j GDS pageRank → networkx pagerank (`:581-660`).

### Пошаговый сценарий
1. GET `/graph/centrality?top=25`.
2. `centrality(db,top)` → `_neo4j_pagerank(top)` (GDS) или `_nx_centrality` (`:627-660`).
3. Сортировка по score desc, срез top.

### Техническая реализация
- API: `GET /api/graph/centrality`. Query: `top:int=25 (1..500)`.
- Ответ: `{status,engine:"neo4j-gds"|"networkx",ranking:[{id,label,name,risk,score}]}`.
- Интеграции: Neo4j GDS / networkx.

### Sequence Diagram
Клиент -> GET /graph/centrality?top -> centrality -> [GDS pageRank ИЛИ nx.pagerank] -> ranking desc.

### Состояния: начальное → ranking / disabled 503.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| 503 disabled | networkx нет | 503 JSON | Установить networkx |
| Пустой граф | Нет узлов | ranking:[] | Сбор |
| top вне 1..500 | Query | 422 | Корректный top |

### Права доступа: открыто.

### Edge Cases: пустой граф → ranking:[]; GDS нет → networkx fallback. Деградация graceful.

### Пример
GET `/api/graph/centrality?top=5` → `{engine:"networkx",ranking:[{id:"Wallet:ent9",name:"bc1q...",score:0.084},...]}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Запрос | top | PageRank | Топ-узлы |

---

## 14. GET /graph/clusters — подозрительные кластеры (общие реквизиты)

### Общая информация
- Название: Кластеры аккаунтов по общему wallet/phone.
- Назначение: сильный сигнал координации — один кошелёк/телефон у ≥N аккаунтов.
- Где: `graph_intel.py(router):80-93`; логика `graph_intel.py:666-795`.

### Бизнес-логика
Находит идентификаторы (только wallet/phone), используемые ≥`min_accounts` различными аккаунтами. Neo4j по типизированному графу (`MATCH (a:Account)-[:USES]->(id) WHERE id:Wallet OR id:Phone`, `:691-700`) → Postgres-вычисление (`_pg_clusters`, `:724-795`).

### Пошаговый сценарий
1. GET `/graph/clusters?min_accounts=2`.
2. `suspicious_clusters(db,min_accounts)`; Neo4j или Postgres.
3. Postgres: case→account через video, entity(wallet/phone)→accounts, фильтр ≥min, имена аккаунтов (`:742-787`).
4. Сортировка по числу аккаунтов desc.

### Техническая реализация
- API: `GET /api/graph/clusters`. Query: `min_accounts:int=2 (2..50)`.
- Ответ: `{status,engine:"neo4j"|"postgres",count,clusters:[{identifier,identifier_key,identifier_type,risk,accounts:[{id,name,risk}]}]}`.
- БД: `cases`, `videos`, `case_entities`, `entities`, `accounts`.

### Sequence Diagram
Клиент -> GET /graph/clusters?min_accounts -> suspicious_clusters -> [Neo4j USES ИЛИ Postgres join] -> кластеры desc.

### Состояния: начальное → кластеры / disabled 503.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| 503 disabled | сбой | 503 JSON | Логи |
| Нет кластеров | Нет общих wallet/phone | count:0 | Норма |
| min_accounts вне 2..50 | Query | 422 | Корректное значение |

### Права доступа: открыто.

### Edge Cases: учитываются только wallet/phone (telegram/website — нет, в отличие от `/operators`). Аккаунт без видео не попадает (нет case→account). Деградация Neo4j→Postgres.

### Пример
GET `/api/graph/clusters?min_accounts=2` → `{engine:"postgres",count:1,clusters:[{identifier:"bc1q...",identifier_type:"wallet",accounts:[{name:"aviator_pro"},{name:"aviator_vip"}]}]}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Запрос | min_accounts | shared wallet/phone | Кластеры |

---

## 15. POST /graph/rebuild — перепроекция типизированного графа

### Общая информация
- Название: Пересборка типизированного Neo4j-графа.
- Назначение: спроецировать Postgres в типизированный property-граф (MERGE) для аналитики.
- Где: `graph_intel.py(router):96-108`; логика `graph_intel.py:261-344`.

### Бизнес-логика
Перестраивает GI-граф в Neo4j (типизированные узлы Person/Account/Wallet/... и связи OWNS/USES/APPEARS_IN/MENTIONS/CONNECTED_TO/PART_OF). Идемпотентно (MERGE), сначала `MATCH (n:GI) DETACH DELETE`. Без Neo4j проекция всё равно считается, `synced=false`.

### Пошаговый сценарий
1. POST `/graph/rebuild`.
2. `build_typed_graph(db)`: `_project_from_postgres` (`:271-272`).
3. Если `GRAPH_INTEL_SYNC_NEO4J` (дефолт true) → `_sync_to_neo4j` (MERGE, `:302-344`).
4. `record` capability; ответ `{status,synced,nodes,edges,labels,reason}`.
5. Router: status=error → 503; исключение → 503 (`:106-108`).

### Техническая реализация
- API: `POST /api/graph/rebuild`. Тела нет.
- Ответ: `{status:"ok"|"error",synced:bool,nodes,edges,labels:[...],reason}`.
- БД: чтение всех ключевых таблиц + `case_relations` (CONNECTED_TO, `:176-179`).
- Интеграция: Neo4j (опц.). Метки/типы рёбер из фиксированного allow-list (безопасная интерполяция в Cypher, `:321-340`).

### Sequence Diagram
Клиент -> POST /graph/rebuild -> build_typed_graph -> _project_from_postgres -> [_sync_to_neo4j MERGE если флаг] -> {nodes,edges,synced}.

### Состояния: начальное → проекция → synced true/false / error 503.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| 503 status=error | Сбой проекции | 503 JSON (`:106-107`) | Логи `amw.graph_intel` |
| synced=false | Neo4j недоступен/флаг off | 200, reason | Поднять Neo4j |
| 503 исключение | Непойманное | 503 JSON | Логи |

### Права доступа: открыто; синтетический admin. [ПРЕДПОЛОЖЕНИЕ: запись в Neo4j без авторизации.]

### Edge Cases: флаг `GRAPH_INTEL_SYNC_NEO4J=false` → проекция без записи (reason «disabled via...»). Деградация: всегда возвращает счётчики, даже без Neo4j.

### Пример
POST `/api/graph/rebuild` → `{status:ok,synced:false,nodes:142,edges:330,labels:["Account","Case","Wallet",...],reason:"neo4j unavailable"}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Пересборка | POST rebuild | проекция+MERGE | nodes/edges/synced |

---

## 16. GET /export/iocs.csv|json|stix — экспорт IOC

### Общая информация
- Название: Экспорт индикаторов компрометации.
- Назначение: выгрузить все сущности как IOC в CSV/JSON/STIX 2.1 для внешних систем.
- Для кого: аналитик / threat-intel интеграции.
- Где: `intel_ops.py:203-318`; UI `IocExportCard` в `ops/page.tsx:77-115`.

### Бизнес-логика
Превращает entity-таблицу в фид IOC: тип, значение, риск, связанные кейсы, даты. CSV — для Excel, JSON — машиночитаемый, STIX — для TIP-платформ.

### Пошаговый сценарий
1. На `/ops` пользователь жмёт ссылку-скачивание (`<a href download>`, `ops/page.tsx:97-110`).
2. `_ioc_rows` (`intel_ops.py:177-200`): все entities + map entity→case_ids.
3. CSV (`:203-227`): writer заголовок + строки, `linked_cases` через `;`. StreamingResponse text/csv, attachment.
4. JSON (`:230-242`): `{generated_at,count,iocs:[...]}`.
5. STIX (`:265-318`): для каждой строки `_stix_pattern` по типу (`:245-262`), формирует indicator-объект (id UUID-подобный, pattern, confidence=clamp(risk,0..100)); bundle.

### Техническая реализация
- API: `GET /api/export/iocs.csv` | `.json` | `.stix`.
- Ответ: StreamingResponse с Content-Disposition attachment (iocs.csv/iocs.json/iocs.stix.json).
- STIX-паттерны: wallet→`financial-account:account_number`, website/domain→`domain-name:value`, email→`email-addr:value`, phone→`phone-number:value`, telegram→`user-account:account_login`, иначе artifact (`:251-262`).
- БД: `entities`, `case_entities`.
- Ошибки сбора: `_ioc_rows` ловит исключения, возвращает что успело (`:198-199`).

### Sequence Diagram
Пользователь -> /ops -> клик ссылки -> GET /export/iocs.* -> _ioc_rows -> Postgres (entities,case_entities) -> CSV/JSON/STIX StreamingResponse -> файл скачивается.

### Состояния: начальное (клик) → конечное (файл-загрузка).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Сбой сбора | Ошибка БД | `_ioc_rows` вернёт частичный/пустой список | Логи |
| Пустой фид | Нет сущностей | CSV только заголовок / iocs:[] | Сбор данных |
| STIX без pattern | Пустое значение | строка пропускается (`:271-272`) | Норма |

### Права доступа: открыто; синтетический admin.

### Edge Cases
- Кавычки в value: STIX убирает `'` (`:248`).
- Пустое значение: STIX/паттерн None → пропуск.
- Деградация: чистый Postgres + stdlib (csv/json), без внешних зависимостей.

### Пример
GET `/api/export/iocs.stix` → bundle с indicator `{pattern:"[domain-name:value='scam-aviator.top']",confidence:84,name:"website: scam-aviator.top"}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Экспорт | Клик CSV/JSON/STIX | _ioc_rows + сериализация | Скачанный файл |

---

## 17. POST /watchlists/import — импорт списка наблюдения

### Общая информация
- Название: Импорт терминов в watchlist из CSV.
- Назначение: массово добавить термины наблюдения (keyword/handle/url) с уровнем серьёзности.
- Для кого: аналитик.
- Где: `intel_ops.py:328-396`; UI `WatchlistImportCard` в `ops/page.tsx:120-205`.

### Бизнес-логика
Пополняет таблицу `watchlists` загрузкой CSV (term[,type[,severity]]). Дедуп по slug/term, пропуск заголовка. Пишет ActivityEvent.

### Пошаговый сценарий
1. Пользователь выбирает CSV (`ops/page.tsx:155-168`), `apiUpload('/watchlists/import',FormData)`.
2. Backend читает файл utf-8-sig (`:333-334`); ошибка чтения → `{created:0,error}` (`:335-336`).
3. csv.reader по строкам: первая ячейка=term (пусто → skip), второй заголовок-термин пропускается (`:350`); type=cells[1]||"keyword", severity=cells[2]||"high" (`:352-353`).
4. `_slug(term)` (`:324-325`); если slug существует и термин совпадает → skip (skipped++); иначе суффикс `_i` (`:357-367`).
5. `Watchlist(id,term,type,severity,note="Импорт из файла")` add; created++ (`:369-378`).
6. Если created>0 — ActivityEvent kind=system actor=intel-ops (`:380-389`); commit. Ошибка → rollback + `{created,skipped,error}`.
7. UI показывает «Импорт завершён: добавлено N, пропущено M».

### Техническая реализация
- API: `POST /api/watchlists/import`. Тело: multipart `file` (UploadFile).
- Ответ: `{created:int,skipped:int}` либо с `error`.
- БД: `watchlists` (запись), `activity_events` (audit).
- Событие: ActivityEvent с meta `{created,skipped}`.

### Sequence Diagram
Пользователь -> /ops -> выбор CSV -> apiUpload(POST /watchlists/import) -> read+csv.reader -> dedup slug -> Watchlist.add + ActivityEvent -> Postgres -> {created,skipped}.

### Состояния
- Начальное: busy=true (загрузка).
- Конечное: success-блок / error-блок.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Сбой чтения файла | Битый файл | `{created:0,error}` 200 | Корректный CSV |
| Сбой записи | Ошибка БД | rollback + error 200 | Проверить таблицу |
| Дубликаты | Термин уже есть | skipped++, не дублируется | Норма |

### Права доступа: открыто; синтетический admin. [ПРЕДПОЛОЖЕНИЕ: запись без авторизации.]

### Edge Cases
- Пустые строки/ячейки: пропускаются.
- BOM: снимается utf-8-sig.
- Логика dedup имеет потенциальный баг: цикл `while db.get(Watchlist,slug)` может зациклиться/неверно нарастить суффикс при разных терминах с одинаковым slug-базой [ПРЕДПОЛОЖЕНИЕ — проверка совпадения только на исходном slug].
- Конкурентный импорт: возможны гонки на slug (нет блокировки) [ПРЕДПОЛОЖЕНИЕ].

### Пример
CSV `aviator,keyword,critical\nt.me/vip,handle,high` → `{created:2,skipped:0}` + ActivityEvent «Импортировано терминов: 2».

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Импорт | Загрузка CSV | парсинг+dedup+add | created/skipped |

---

## 18. POST /monitors — поставить сущность на мониторинг

### Общая информация
- Название: Создание монитора сущности.
- Назначение: зафиксировать базовую линию (число кейсов, риск) для отслеживания изменений.
- Где: `intel_ops.py:406-445`; модель `models_ops.py:EntityMonitor`; UI-кнопка в `entities/[id]/page.tsx:117-128`.

### Бизнес-логика
Пользователь «следит» за сущностью; система запоминает baseline_cases/baseline_risk, чтобы позже показывать дельту (рост числа кейсов = разрастание сети). Пишет ActivityEvent.

### Пошаговый сценарий
1. На карточке сущности «Следить за сущностью» → `apiPost('/monitors',{entity_id})`.
2. `_ensure_tables()` создаёт таблицу `entity_monitors` idempotent (`:408`, `:40-48`).
3. `db.get(Entity,id)`; None → `{status:not_found}` (`:412-414`).
4. `_entity_metrics` (`:56-66`): число связанных кейсов и средний риск.
5. Создаёт `EntityMonitor(entity_id,baseline_cases,baseline_risk,active=true,last_checked=now)` + ActivityEvent; commit (`:417-434`).
6. Ответ `{status:created,id,entity_id,baseline_cases,baseline_risk}`; UI → «Отслеживается».

### Техническая реализация
- API: `POST /api/monitors`. Тело: Pydantic `MonitorBody{entity_id:str}` (`:402-404`).
- Ответ: `{status:"created"|"not_found"|"error",...}`.
- БД: `entity_monitors` (запись), `entities`/`cases`/`case_entities` (чтение), `activity_events` (audit).

### Sequence Diagram
Пользователь -> карточка сущности -> apiPost(POST /monitors) -> _ensure_tables -> get(Entity) -> _entity_metrics -> EntityMonitor.add + ActivityEvent -> Postgres -> {created}.

### Состояния: начальное followBusy → created/not_found/error.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| not_found | Нет сущности | `{status:not_found}` 200 | Проверить id |
| error | Сбой БД | rollback + `{status:error}` 200 | Логи |

### Права доступа: открыто; синтетический admin.

### Edge Cases
- Дубликаты: можно создать несколько мониторов одной сущности (нет уникального ограничения) [ФАКТ].
- UI тихо игнорирует ошибку (`[id]/page.tsx:123-124`).
- Деградация: Postgres-only, ключей не требует.

### Пример
POST `/api/monitors {"entity_id":"ent9"}` → `{status:created,id:5,baseline_cases:3,baseline_risk:88.0}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Создание | «Следить» | EntityMonitor.add | Монитор активен |

---

## 19. GET /monitors — список мониторов с дельтой

### Общая информация
- Название: Мониторинг сущностей (список).
- Назначение: показать отслеживаемые сущности и изменение числа кейсов относительно baseline.
- Где: `intel_ops.py:448-491`; UI `MonitorsCard` в `ops/page.tsx:210-319`.

### Бизнес-логика
Каждый GET пересчитывает текущие метрики и дельту, обновляет `last_checked`. Поднимает наверх изменившиеся (`changed=delta>0`).

### Пошаговый сценарий
1. `/ops` → `useApi('/monitors')`.
2. `_ensure_tables`; выбор активных мониторов desc по created_at (`:454-459`).
3. Для каждого: текущие `_entity_metrics`, `delta=current-baseline`, обновление `last_checked=now` (`:464-483`).
4. commit; сортировка по (changed, delta_cases) desc; `{items,count}`.

### Техническая реализация
- API: `GET /api/monitors`.
- Ответ: `{items:[{id,entity_id,entity_type,entity_value,baseline_cases,baseline_risk,current_cases,current_risk,delta_cases,changed,created_at,last_checked}],count}`.
- БД: чтение/обновление `entity_monitors`, чтение `entities`/`cases`/`case_entities`. GET с побочной записью last_checked [ФАКТ].

### Sequence Diagram
Пользователь -> /ops -> useApi(GET /monitors) -> _ensure_tables -> active monitors -> per monitor _entity_metrics + update last_checked -> Postgres -> {items,count}.

### Состояния: начальное loading → таблица / EmptyState / ErrorState.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| error | Сбой БД | rollback + `{items:[],error}` 200 | Логи |
| Пусто | Нет мониторов | EmptyState | Добавить монитор |

### Права доступа: открыто.

### Edge Cases: удалённая сущность → entity_type="", value=entity_id (`:473-474`). GET под нагрузкой пишет в БД (потенциальные конкурентные коммиты) [ПРЕДПОЛОЖЕНИЕ].

### Пример
GET `/api/monitors` → `items:[{entity_value:"bc1q...",baseline_cases:3,current_cases:5,delta_cases:2,changed:true}]`. UI: бейдж «Есть новые», дельта +2 красным.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Просмотр | /ops | recompute+delta | Таблица мониторов |

---

## 20. DELETE /monitors/{monitor_id} — удалить монитор

### Общая информация
- Название: Прекращение мониторинга.
- Назначение: удалить запись монитора.
- Где: `intel_ops.py:494-509`; UI кнопка-корзина в `MonitorsCard` (`ops/page.tsx:298-308`).

### Бизнес-логика
Снимает сущность с наблюдения.

### Пошаговый сценарий
1. Клик корзины → `apiDelete('/monitors/{id}')` → reload.
2. `_ensure_tables`; `db.get(EntityMonitor,id)`; None → `{status:not_found}` (`:500-502`).
3. delete + commit → `{status:deleted,deleted:id}`.

### Техническая реализация
- API: `DELETE /api/monitors/{monitor_id}`. Path: `monitor_id:int`.
- Ответ: `{status:"deleted"|"not_found"|"error",deleted}`.
- БД: `entity_monitors` (удаление).

### Sequence Diagram
Пользователь -> корзина -> apiDelete(DELETE /monitors/{id}) -> get(EntityMonitor) -> delete+commit -> Postgres -> {deleted} -> reload списка.

### Состояния: removing=id → удалён/не найден.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| not_found | Нет монитора | `{status:not_found}` 200 | Обновить список |
| error | Сбой БД | rollback + error 200 | Логи |
| 422 | monitor_id не int | FastAPI 422 | Корректный id |

### Права доступа: открыто; синтетический admin.

### Edge Cases: повторное удаление → not_found. Конкурентное удаление безопасно (get вернёт None).

### Пример
DELETE `/api/monitors/5` → `{status:deleted,deleted:5}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Удаление | Корзина | delete | Монитор снят |

---

## 21. GET /cases/{case_id}/duplicates — дубликаты/перезаливы

### Общая информация
- Название: Детекция перезаливов по перцептивному хешу.
- Назначение: найти кейсы/видео-копии одного ролика (расстояние Хэмминга ≤10).
- Где: `backend/app/routers/duplicates.py:47-124`. UI домена в списке не назван; вызывается из карточки кейса [ПРЕДПОЛОЖЕНИЕ].

### Бизнес-логика
Перезалив одного видео разными аккаунтами — признак скоординированной кампании. Сравнивает phash целевого кейса со всеми `MediaHash`, исключая сам кейс/видео.

### Пошаговый сценарий
1. GET `/cases/{case_id}/duplicates`.
2. Берёт `MediaHash` по case_id, иначе по video_id кейса (`:52-64`).
3. Нет phash → `{items:[],note:"Перцептивный хеш недоступен"}` (`:66-71`).
4. По всем прочим MediaHash считает min Hamming до целевых phash; если ≤10 — лучший на кейс/видео (`:74-101`).
5. Обогащает именем аккаунта `_account_for_video` (`:127-140`); similarity_pct=(64-d)/64*100 (`:39-41`).
6. Сортировка по distance; `{items}`.

### Техническая реализация
- API: `GET /api/cases/{case_id}/duplicates`.
- Ответ: `{items:[{case_id,video_id,account,distance,similarity_pct}]}` или с `note`.
- БД: `media_hashes`, `cases`, `videos`, `accounts`.
- Интеграция: `app.providers.phash.hamming`. Все ошибки → `{items:[],note}` 200 (`:119-124`).

### Sequence Diagram
Клиент -> GET /cases/{id}/duplicates -> phash кейса -> сравнение со всеми MediaHash (hamming≤10) -> account-обогащение -> Postgres -> {items}.

### Состояния: начальное → items / note (нет хеша/сбой).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Нет phash | Нет изображения/хеша | `{items:[],note}` 200 | Запустить phash |
| Сбой | Исключение | `{items:[],note}` 200 | Логи `amw.duplicates` |
| Нет дублей | Уникальный ролик | items:[] | Норма |

### Права доступа: открыто; синтетический admin.

### Edge Cases
- Целевой кейс без видео: target_video_id None, исключения по нему не срабатывают.
- Деградация: при отсутствии MediaHash — note. Производительность: O(N) по всем хешам [ПРЕДПОЛОЖЕНИЕ].

### Пример
GET `/api/cases/c1/duplicates` → `items:[{case_id:"c7",account:"aviator_vip",distance:4,similarity_pct:94}]`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Запрос | duplicates | hamming сравнение | Перезаливы |

---

## 22. GET /operators — атрибуция операторов

### Общая информация
- Название: Операторы и перезаливы.
- Назначение: кластеризовать аккаунты в «операторов» по общим реквизитам (wallet/telegram/website) и перезаливам (phash).
- Для кого: аналитик.
- Где: `duplicates.py:146-329`; страница `frontend/app/operators/page.tsx`.

### Бизнес-логика
Выявляет единый источник кампаний за разными «масками». Граф аккаунтов: ребро по общей сущности (wallet/telegram/website) и/или по совпадающим phash (≤10). Связные компоненты ≥2 аккаунтов = оператор, с реквизитами, сетями, числом перезаливов, кейсами и средним риском.

### Пошаговый сценарий
1. `/operators` → `useApi('/operators')`.
2. Карты video→account/campaign, case→account/risk, entity→accounts (`:155-186`).
3. networkx (lazy); нет → `{operators:[],note:"...(networkx)"}` (`:191-198`).
4. Рёбра по общим сущностям типов wallet/telegram/website (`_SHARED_TYPES`, `:211-222`) + рёбра по phash (`:227-246`).
5. connected_components ≥2 → operator: shared_wallets/telegram/domains, reposts, network_names, cluster_cases, risk_avg, account_labels (`:251-317`).
6. Сортировка по (число аккаунтов, risk_avg) desc.

### Техническая реализация
- API: `GET /api/operators`.
- Ответ: `{operators:[{id:"op-N",accounts:[...],networks:[...],shared_wallets:[...],shared_telegram:[...],reposts,cases,risk_avg}],note?}`.
- БД: `videos`, `accounts`, `campaigns`, `cases`, `entities`, `case_entities`, `media_hashes`.
- Интеграция: networkx (lazy), phash.hamming. Ошибки → graceful 200.

### Sequence Diagram
Пользователь -> /operators -> useApi(GET /operators) -> [networkx?] -> граф аккаунтов (общие реквизиты + phash) -> connected_components≥2 -> Postgres -> {operators} -> карточки операторов.

### Состояния: начальное loading → карточки / EmptyState «Операторы не выявлены» / note / ErrorState.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| networkx нет | Не установлен | `{operators:[],note}` 200 | Установить networkx |
| Нет операторов | Нет общих реквизитов | EmptyState | Норма |
| Сбой | Исключение | `{operators:[],note}` 200 | Логи |

### Права доступа: открыто; синтетический admin.

### Edge Cases
- Учитываются wallet/telegram/website (не phone/email) — отличие от `/graph/clusters` (wallet/phone).
- Аккаунт без видео не имеет case→account, не участвует.
- Деградация: без networkx — note, UI показывает предупреждение (`operators/page.tsx:79-83`).

### Пример
GET `/api/operators` → `operators:[{id:"op-1",accounts:["aviator_pro","aviator_vip"],networks:["Aviator VIP Signals"],shared_wallets:["bc1q..."],reposts:3,cases:7,risk_avg:88.5}]`. UI: карточка с чипами @aviator_pro, кошельком, сетью.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Просмотр | /operators | граф аккаунтов | Операторы |
| Деградация | нет networkx | note | Предупреждение |

---

## 23. GET /patterns — каталог паттернов обнаружения

### Общая информация
- Название: Паттерны обнаружения с покрытием.
- Назначение: показать библиотеку поведенческих/лингвистических индикаторов и сколько кейсов их триггерили.
- Для кого: аналитик.
- Где: `backend/app/routers/patterns.py:16-34`; каталог `backend/app/patterns.py:PATTERNS`; страница `frontend/app/patterns/page.tsx`.

### Бизнес-логика
Поддерживает «объяснимый риск»: каталог 8 паттернов (unlicensed_casino, crash_predictor, guaranteed_income, aggressive_invest_call, referral_recruitment, wallet_solicitation, impersonation_giveaway, offplatform_funnel) по каналам (visual/speech/network/ocr) и категориям фрода. Считает живое покрытие по `Case.indicators`.

### Пошаговый сценарий
1. `/patterns` → `useApi('/patterns')`.
2. Backend считает total_cases, проходит `Case.indicators` (JSON), считает Counter по `id` (`patterns.py:18-23`).
3. Для каждого PATTERN добавляет `matches` и `coverage_pct = matches/total*100` (`:25-32`).
4. Сортировка по matches desc; `{items,total_cases}`.
5. UI рисует карточки: иконка канала, severity, категория, фразы (первые 5), прогресс-бар покрытия.

### Техническая реализация
- API: `GET /api/patterns`.
- Ответ: `{items:[{id,name,category,channel,severity,description,phrases,matches,coverage_pct}],total_cases}`.
- БД: `cases` (поле `indicators` JSON).
- Каталог статичен (`patterns.py`); `match_indicators` (`:103-120`) используется при анализе кейсов (вне этого endpoint).

### Sequence Diagram
Пользователь -> /patterns -> useApi(GET /patterns) -> count(Case) + Counter по Case.indicators -> Postgres -> {items,total_cases} -> карточки паттернов.

### Состояния: начальное loading (CardSkeleton) → сетка карточек / ErrorState.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| total_cases=0 | Нет кейсов | coverage_pct=0 (защита от деления, `:30`) | Сбор данных |
| Сбой БД | Postgres | 500 → ErrorState | Восстановить |

### Права доступа: открыто; синтетический admin.

### Edge Cases
- indicators=None/[]: пропускается (`:21`).
- Паттерн без совпадений: matches=0, coverage 0.
- Деградация: статический каталог всегда доступен; зависит только от Postgres.

### Пример
GET `/api/patterns` → `total_cases:120, items:[{id:"wallet_solicitation",severity:"critical",matches:44,coverage_pct:36.7},...]` (сортировка по matches). UI: карточка с прогресс-баром 36.7%.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| Просмотр | /patterns | Counter по indicators | Карточки + покрытие |

---

## Сводка по capability-gating домена [ФАКТ]
- Реальное обогащение (`/enrichment/*`): домены (WHOIS/RDAP/DNS/SSL), кошельки (Blockchair без ключа, Etherscan по `ETHERSCAN_API_KEY`, Tronscan), Telegram (Telethon) — иначе `{"status":"unavailable"}`.
- Mock-обогащение в карточке сущности (`entities.enrich`) — детерминированный псевдо-фид из SHA256, всегда доступен, не сеть.
- Графовая аналитика (`/graph/*`): Neo4j (+GDS Louvain/PageRank) → networkx (+python-louvain) → connected-components/Postgres. `mode()` сообщает real/fallback.
- Авто-кластеры/операторы: networkx lazy; без него — graceful note.
- Geo-провайдер (`providers/geo.py`): phone — offline real (phonenumbers + bundled centroids), IP — MaxMind GeoLite2 по `GEOIP_DB_PATH`+geoip2, domain — dnspython→geocode_ip; иначе fallback/disabled. (Используется geo-роутерами вне явного списка; в данном домене граничит с обогащением.)

## Замеченные риски/нестыковки (для отчёта)
- [ФАКТ] Ни один endpoint домена не объявляет `require_role` — операции записи (`/enrichment/refresh`, `/watchlists/import`, `/monitors`, `/graph/rebuild`) открыты даже при `AUTH_ENABLED=true`.
- [ФАКТ] `GET /monitors` выполняет запись (`last_checked`) — побочный эффект на GET.
- [ФАКТ] `campaigns.py` вызывает `.isoformat()` на датах без None-защиты (`:24`,`:59`) — риск 500 при NULL; в `networks.py` это обёрнуто `_iso`.
- [ФАКТ] `POST /monitors` не предотвращает дубли мониторов на одну сущность.
- [ПРЕДПОЛОЖЕНИЕ] dedup-цикл в `/watchlists/import` (`:357-367`) может некорректно обрабатывать коллизии slug для разных терминов.
- [ФАКТ] UI карточки сети помечает шаблонное `_build_explanation` бейджем «ИИ», хотя это не LLM.


---

## Домен: Риск-движок и ML-детекция (ASR, NER, OCR, объекты, лица)

Сквозные факты домена, на которые опираются все разборы ниже:

- [ФАКТ] Все роутеры домена монтируются под префиксом `/api`: `risk`, `asr`, `faces`, `ner` подключаются как «production provider routers» через `importlib` (`backend/app/main.py:63-66`, `247-253`), а `threats`, `videos` — как MVP-роутеры (`main.py:225`, `233`, `244`).
- [ФАКТ] Ни один endpoint домена не использует `Depends(require_role/get_current_user)` — в `risk.py`, `asr.py`, `ner.py`, `faces.py`, `threats.py`, `videos.py` единственная зависимость это `Depends(get_db)`. Доступ управляется только глобальным security/rate-limit middleware, которое опционально (`main.py:198-211`). Роли: `("admin", "analyst", "viewer")` (`backend/app/security/auth.py:31`).
- [ФАКТ] Принцип capability-gating: провайдеры детектят зависимости через `importlib.util.find_spec` (`backend/app/capabilities.py:26-34`) и пишут режим `real|fallback|disabled` в реестр `record(...)` (`capabilities.py:48-56`). Heavy-зависимости импортируются лениво внутри функций.
- [ФАКТ] Endpoints домена спроектированы «никогда не отдавать 500 из-за отсутствия ключа/модуля» — вместо этого `{status: disabled|fallback|error}` с HTTP 200 (комментарии и реализация в `risk.py:4-5`, `asr.py:4-5`, `ner.py:4-5`).

---

## 1. GET /risk/model-info

### Общая информация
- **Название:** Информация о ML-модели риска.
- **Назначение:** описать персистированную gradient-boosting модель и доступные ML-библиотеки.
- **Для кого:** аналитик / админ (мониторинг состояния ML-слоя).
- **Где расположен:** endpoint `GET /api/risk/model-info` — `backend/app/routers/risk.py:33-38`; логика — `backend/app/ml/risk_model.py:868-899`.

### Бизнес-логика
[ФАКТ] Решает задачу прозрачности: показывает, обучена ли модель (`status: loaded|no_model`), какой backend (lightgbm/sklearn), когда обучена, на скольких сэмплах, какие библиотеки установлены, и текущий `ml_weight`. Используется перед запуском скоринга/обучения, чтобы понять, в каком режиме работает движок (`real` vs `fallback` эвристика).

### Пошаговый сценарий
1. Пользователь/служба запрашивает `GET /api/risk/model-info`.
   - Frontend: нет выделенной страницы в перечне (вызывается из системных/диагностических панелей) [ПРЕДПОЛОЖЕНИЕ].
   - Backend: `model_info()` вызывает `risk_model.model_info()` и добавляет `provider="risk-ml"` (`risk.py:36-38`).
   - Сервисы: `risk_model._load_model(force=True)` пытается прочитать joblib-файл (`risk_model.py:869`, `705-729`).
   - Данные: модель читается с диска `MODEL_DIR/risk_gbm.joblib` (`risk_model.py:137-142`).
   - Сохранение: нет.
   - Проверки: `has_module("joblib")` и существование файла (`risk_model.py:709-713`).
   - Ограничения: версия модели сверяется с `_MODEL_VERSION="risk_gbm.v1"`, при несовпадении — warning (`risk_model.py:720-723`).

### Техническая реализация
- **API:** `GET /api/risk/model-info`.
- **Тело запроса:** нет.
- **Структура ответа (модель не обучена):** `{status:"no_model", mode, model_version, model_path, feature_count, libraries:{lightgbm,sklearn,networkx,joblib,scipy}, ml_weight, provider}` (`risk_model.py:877-886`).
- **Ответ (модель загружена):** `{status:"loaded", mode:"real", backend, model_version, trained_at, n_samples, n_positives, model_path, feature_count, libraries, ml_weight, provider}` (`risk_model.py:887-899`).
- **Валидации (Pydantic):** нет (нет тела).
- **Бизнес-правила:** `mode()` = `real`, если `(lightgbm|sklearn) AND joblib`, иначе `fallback` (`risk_model.py:125-134`); `feature_count = len(FEATURE_NAMES)` = 32 NLP + 7 лекс + 10 мета + 4 граф + 5 риск = 58 [ФАКТ, `risk_model.py:105-107`].
- **Таблицы/модели БД:** нет (читается файл модели).
- **Очереди/события/интеграции:** нет.

### Sequence Diagram
Пользователь -> HTTP GET /api/risk/model-info -> risk.model_info() -> risk_model.model_info() -> _load_model(force) -> joblib.load(MODEL_DIR/risk_gbm.joblib) -> dict-ответ -> Пользователь.

### Состояния
- Начальное: модель может быть/не быть на диске.
- Промежуточные: попытка загрузки joblib.
- Конечное: `no_model` либо `loaded`.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| Файла модели нет | Модель не обучалась | `status:"no_model"`, HTTP 200 | вызвать `POST /risk/train` |
| Битый joblib-файл | Повреждение/несовместимость | warning в лог, `_LOADED=False`, `no_model`, HTTP 200 | переобучить модель |
| Несовпадение версии | `version != risk_gbm.v1` | warning, но payload возвращается | переобучить под новую версию |

### Права доступа
[ФАКТ] Нет route-guard; при `AUTH_ENABLED=false` — синтетический admin; при включённой авторизации доступ ограничен только глобальным middleware (роль не проверяется на уровне endpoint).

### Edge Cases
- Пустой/отсутствующий `MODEL_DIR` — `no_model`.
- joblib не установлен — `_load_model` возвращает None → `no_model`, при этом `mode()` будет `fallback`.
- Конкурентность: `_LOADED` кэш, но `force=True` всегда перечитывает — безопасно.

### Пример
Среда без обученной модели, sklearn+joblib установлены:
```
GET /api/risk/model-info
→ {"status":"no_model","mode":"real","model_version":"risk_gbm.v1",
   "model_path":"/app/models/risk_gbm.joblib","feature_count":58,
   "libraries":{"lightgbm":false,"sklearn":true,"networkx":true,"joblib":true,"scipy":true},
   "ml_weight":"0.5","provider":"risk-ml"}
```

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | GET model-info | `_load_model(force=True)` | загрузка/отсутствие модели |
| 2 | — | сбор libraries + версии | dict-снимок |
| 3 | получает JSON | — | статус ML-слоя |

---

## 2. POST /risk/train

### Общая информация
- **Название:** Обучение ML-слоя риска.
- **Назначение:** (пере)обучить gradient-boosting модель по размеченным кейсам.
- **Для кого:** админ/аналитик (ML-операции).
- **Где расположен:** `POST /api/risk/train` — `backend/app/routers/risk.py:44-70`; логика — `risk_model.train()` (`risk_model.py:567-696`).

### Бизнес-логика
[ФАКТ] Строит обучающую выборку из таблицы `cases`: метка = 1, если `analyst_verdict ∈ {confirmed, escalated}`, иначе 0 (`risk_model.py:415`, `523-524`). Признаки — 58-мерный вектор (NLP-hashing, лексика, метаданные видео/аккаунта, граф `CaseEntity`, риск-сигналы: watchlist/повторные кошельки/телефоны) (`risk_model.py:384-409`, `418-507`). Поддерживает накопление обратной связи аналитиков в качество скоринга.

### Пошаговый сценарий
1. Пользователь шлёт `POST /api/risk/train`.
   - Backend проверяет capability: нужны `(lightgbm|sklearn) AND joblib`; иначе `status:"disabled"` HTTP 200 (`risk.py:52-60`).
2. `risk_model.train(db)`:
   - `_new_classifier()` выбирает LightGBM (200 деревьев) либо sklearn `GradientBoostingClassifier` (150) (`risk_model.py:531-564`).
   - `build_frame(db)` итерирует все кейсы, строит `_ctx_from_case_row` и `feature_vector` (`risk_model.py:510-525`).
   - Сервисы: при наличии `networkx` граф-фичи считаются через nx, иначе pure-python PageRank (`risk_model.py:271-296`, `299-326`).
   - Данные передаются: транскрипты видео, метрики видео/аккаунта, связи `CaseEntity`, термы `Watchlist`.
   - Проверки: `n >= 8` размеченных кейсов (`risk_model.py:593-600`); оба класса должны присутствовать (`risk_model.py:601-610`).
   - Сохранение: модель сериализуется joblib в `MODEL_DIR/risk_gbm.joblib` с метаданными (`risk_model.py:661-684`).
3. Возврат метрик `{status:"trained", backend, model_version, test_accuracy, auc, samples, positives, features}`.

### Техническая реализация
- **API:** `POST /api/risk/train`.
- **Тело запроса:** нет (использует данные БД).
- **Структура ответа:** `trained` (с метриками), либо `disabled` / `insufficient_data` / `single_class` / `error` (`risk_model.py:576-613`, `risk.py:53-70`); всегда добавляется `provider="risk-ml"`.
- **Валидации (Pydantic):** нет.
- **Бизнес-правила:** train/test split 0.75/0.25 со стратификацией при возможности (`risk_model.py:634-640`); метрики accuracy + ROC-AUC (`risk_model.py:644-651`).
- **Таблицы/модели БД (чтение):** `cases`, `videos`, `accounts`, `case_entities`, `entities`, `watchlists` (`risk_model.py:418-507`, `514-516`).
- **Очереди:** нет (синхронно в request-потоке) — [ПРЕДПОЛОЖЕНИЕ: потенциально долгая операция при большом числе кейсов].
- **События (audit):** прямого `write_audit` в коде нет; глобальный `AuditMiddleware` может логировать запрос (`main.py:206-211`) [ПРЕДПОЛОЖЕНИЕ].
- **Интеграции:** lightgbm/sklearn/joblib/networkx — все опциональны.

### Sequence Diagram
Пользователь -> POST /api/risk/train -> risk.train() -> [capability check] -> risk_model.train(db) -> build_frame -> (Postgres: cases/videos/accounts/case_entities/entities/watchlists) -> _new_classifier.fit -> joblib.dump(/app/models) -> метрики -> Пользователь.

### Состояния
- Начальное: модель отсутствует или старая версия.
- Промежуточные: сбор фреймов, проверки достаточности данных, fit, persist.
- Конечное: `trained` (новый .joblib) либо отказ без обучения.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| Нет lightgbm/sklearn или joblib | Capability-gating | `status:"disabled"` (200) | установить зависимости |
| `insufficient_data` | < 8 размеченных кейсов | 200, обучения нет | разметить больше кейсов (`analyst_verdict`) |
| `single_class` | только один класс меток | 200, обучения нет | добавить confirmed/escalated и негативные |
| Исключение при обучении | любая ошибка fit/IO | `try/except` → `status:"error"` (200) | анализ лога `amw.routers.risk` |
| Ошибка записи файла | диск/права | `record fallback`, `status:"error"` (200) | проверить `MODEL_DIR` |

### Права доступа
[ФАКТ] Route-guard отсутствует — операция доступна любому прошедшему глобальный фильтр; при dev `AUTH_ENABLED=false` — синтетический admin. [ПРЕДПОЛОЖЕНИЕ] По смыслу должна быть admin-only — это потенциальный недочёт авторизации.

### Edge Cases
- Пустая БД кейсов → `insufficient_data`.
- Все кейсы `unreviewed` → метки все 0 → `single_class`.
- lightgbm-only без sklearn metrics → обучение на всём наборе, только train_accuracy (`risk_model.py:621-632`).
- Конкурентные train: оба перезапишут один файл — последний выигрывает; нет блокировки [ПРЕДПОЛОЖЕНИЕ].
- Граф ограничен 50000 рёбер (`risk_model.py:487`).

### Пример
12 кейсов, 5 из них `confirmed`, sklearn установлен:
```
POST /api/risk/train
→ {"status":"trained","backend":"sklearn-gbc","model_version":"risk_gbm.v1",
   "model_path":"/app/models/risk_gbm.joblib","samples":12,"positives":5,
   "features":58,"test_accuracy":0.6667,"auc":0.75,
   "train_samples":9,"test_samples":3,"mode":"real","provider":"risk-ml"}
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | POST train | capability check | продолжить/disabled |
| 2 | — | build_frame по cases | X,y,names |
| 3 | — | fit + eval + persist | .joblib + метрики |
| 4 | получает метрики | record(real) | модель готова к predict |

---

## 3. POST /risk/score/{case_id}

### Общая информация
- **Название:** Гибридный скоринг кейса.
- **Назначение:** вычислить и сохранить гибридный риск (rule + ML) для кейса.
- **Для кого:** аналитик.
- **Где расположен:** `POST /api/risk/score/{case_id}` — `risk.py:82-145`.

### Бизнес-логика
[ФАКТ] Берёт rule-score кейса (`Case.risk_score`, дет. движок `risk_engine.score_case`) и ML-score (`risk_model.predict`), смешивает их `hybrid_score` с весом `RISK_ML_WEIGHT` (default 0.5) (`risk_model.py:839-862`), сохраняет строку в `risk_scores`. Поддерживает приоритизацию кейсов в очереди разбора.

### Пошаговый сценарий
1. `POST /api/risk/score/{case_id}`.
   - Backend: `db.get(Case, case_id)`; если нет — HTTP 404 `{status:"not_found"}` (`risk.py:92-97`).
2. Строит контекст `_ctx_from_case_row` (видео, аккаунт, сущности, граф, watchlist) (`risk.py:76-79` → `risk_model.py:418-507`).
3. `risk_model.predict(ctx)` → `ml_score`, `contributing_factors`, `mode`, `backend`, `model_version` (`risk_model.py:782-833`).
4. `rule_score = Case.risk_score`; `final = hybrid_score(rule, ml)` (`risk.py:102-104`).
5. Сохранение: `RiskScore(case_id, rule_score, ml_score, final_score, factors, model_version)` → `db.commit()`; при ошибке rollback и `persisted=False` (`risk.py:115-132`).
6. Возврат `{status:"ok", rule_score, ml_score, final_score, contributing_factors, mode, backend, model_version, persisted}`.

### Техническая реализация
- **API:** `POST /api/risk/score/{case_id}`.
- **Тело запроса:** нет (только path-param).
- **Ответ:** см. п.5; числа округлены до 2 знаков (`risk.py:134-145`).
- **Валидации:** нет Pydantic-модели; `case_id` — строка.
- **Бизнес-правила:** при отсутствии обученной модели `predict` использует `_heuristic_score` (вклад rule_score×0.40, watchlist, повторные кошельки/телефоны, urgency/money-термы, pagerank, engagement) (`risk_model.py:732-752`); `mode="fallback", backend="heuristic"`.
- **Таблицы:** чтение `cases/videos/accounts/case_entities/entities/watchlists`; запись `risk_scores` (`models_ml.py:17-38`).
- **Очереди/события:** нет (синхронно). Audit — только глобальный middleware [ПРЕДПОЛОЖЕНИЕ].
- **Интеграции:** ML-libs опциональны; networkx опционален.

### Sequence Diagram
Пользователь -> POST /api/risk/score/{id} -> risk.score_case() -> db.get(Case) -> _ctx_from_case_row (Postgres) -> risk_model.predict (joblib model | heuristic) -> hybrid_score -> INSERT risk_scores -> JSON -> Пользователь.

### Состояния
- Начальное: кейс существует/нет.
- Промежуточные: построение контекста, predict, blend.
- Конечное: `ok` (+persisted true/false), `not_found`, `error`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| Кейс не найден | неверный id | `status:"not_found"` HTTP 404 | проверить id |
| Ошибка скоринга | сбой ctx/predict | `try/except` → `status:"error"` (200) | лог `amw.routers.risk` |
| Не записалось в БД | ошибка commit | rollback, `persisted:false`, ответ всё равно `ok` (200) | проверить миграции `risk_scores` |

### Права доступа
[ФАКТ] Нет route-guard. Dev: синтетический admin. Иначе — глобальный middleware.

### Edge Cases
- Нет модели → heuristic-score (всё равно `status:"ok"`).
- Кейс без видео/сущностей → нулевые фичи, score формируется в основном из rule_score.
- Дубликаты: каждый вызов создаёт НОВУЮ строку в `risk_scores` (история, не upsert) — конкурентные вызовы создадут несколько строк.
- `RISK_ML_WEIGHT` вне [0,1] клампится (`risk_model.py:857`).

### Пример
Кейс `case-7`, rule_score=72, модель не обучена (heuristic ml_score=58), weight=0.5:
```
POST /api/risk/score/case-7
→ {"status":"ok","case_id":"case-7","rule_score":72.0,"ml_score":58.0,
   "final_score":65.0,"contributing_factors":[{"feature":"risk_rule_score","contribution":28.8,"label":"Existing rule score"},...],
   "mode":"fallback","backend":"heuristic","model_version":null,"persisted":true}
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | POST score/{id} | get Case | found/404 |
| 2 | — | ctx + predict | ml_score |
| 3 | — | hybrid_score | final |
| 4 | получает JSON | INSERT risk_scores | сохранённый скоринг |

---

## 4. GET /risk/history/{case_id}

### Общая информация
- **Название:** История скоринга кейса.
- **Назначение:** вернуть до 50 последних строк `risk_scores` для кейса.
- **Для кого:** аналитик.
- **Где расположен:** `GET /api/risk/history/{case_id}` — `risk.py:148-179`.

### Бизнес-логика
[ФАКТ] Аудит эволюции риск-оценки кейса (как менялся final/rule/ml score, какая модель). Поддерживает ретроспективу решений.

### Пошаговый сценарий
1. `GET /api/risk/history/{case_id}`.
   - Backend: `select(RiskScore).where(case_id).order_by(created_at desc).limit(50)` (`risk.py:154-159`).
   - Возврат списка `{id, rule_score, ml_score, final_score, factors, model_version, created_at}` (`risk.py:166-178`).

### Техническая реализация
- **API:** `GET /api/risk/history/{case_id}`.
- **Ответ:** `{status:"ok", case_id, history:[...]}`; при сбое БД — `{status:"error", reason, history:[]}` (`risk.py:160-162`).
- **Валидации:** нет.
- **Таблицы:** чтение `risk_scores` (индекс по `case_id`, `created_at`).
- **Очереди/события/интеграции:** нет.

### Sequence Diagram
Пользователь -> GET /api/risk/history/{id} -> risk.history() -> SELECT risk_scores ORDER BY created_at DESC LIMIT 50 -> JSON -> Пользователь.

### Состояния
- Начальное: история есть/пуста.
- Конечное: `ok` со списком (возможно пустым), либо `error`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Сбой запроса | таблицы нет/БД недоступна | `status:"error"`, `history:[]` (200) | проверить миграцию/БД |
| Нет истории | кейс не скорился | `status:"ok"`, `history:[]` | вызвать `/risk/score/{id}` |

### Права доступа
[ФАКТ] Без route-guard.

### Edge Cases
- Несуществующий case_id — не проверяется, вернёт пустой `history` (не 404).
- Лимит 50 (старые записи не видны).

### Пример
```
GET /api/risk/history/case-7
→ {"status":"ok","case_id":"case-7","history":[
    {"id":12,"rule_score":72.0,"ml_score":58.0,"final_score":65.0,
     "factors":[...],"model_version":"","created_at":"2026-06-18T08:00:00"}]}
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | GET history/{id} | SELECT risk_scores | список строк |
| 2 | получает JSON | сериализация | хронология скоринга |

---

## 5. GET /asr/status

### Общая информация
- **Название:** Статус ASR-провайдера.
- **Назначение:** сообщить, доступна ли реальная транскрипция и какой движок/модель.
- **Для кого:** аналитик/админ/диагностика.
- **Где расположен:** `GET /api/asr/status` — `routers/asr.py:32-42`; mode — `providers/asr.py:41-45`.

### Бизнес-логика
[ФАКТ] Показывает capability ASR-слоя: `real`, если установлен `faster_whisper` или `whisper`, иначе `fallback`. Используется для понимания, будет ли транскрипция работать на реальном движке.

### Пошаговый сценарий
1. `GET /api/asr/status` → `asr_provider.mode()` → `{provider:"asr-whisper", mode, engine, model(WHISPER_MODEL=large-v3), device(WHISPER_DEVICE=auto)}` (`asr.py:35-42`).

### Техническая реализация
- **API:** `GET /api/asr/status`. Тело: нет.
- **Ответ:** `{provider, mode, engine, model, device}`.
- **Бизнес-правила:** `mode()` = real при `has_module("faster_whisper")|"whisper"` (`providers/asr.py:43-45`).
- **БД/очереди/события:** нет. Конфиг из env (`capabilities.env`).

### Sequence Diagram
Пользователь -> GET /api/asr/status -> asr.status() -> asr_provider.mode() (find_spec) -> JSON -> Пользователь.

### Состояния
- Конечное: `real` или `fallback`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| — | endpoint детерминирован | всегда 200 | — |

### Права доступа
[ФАКТ] Без route-guard.

### Edge Cases
- Нет whisper-движков → `mode:"fallback", engine:"none"`.
- env не задан → дефолты `large-v3`/`auto`.

### Пример
```
GET /api/asr/status
→ {"provider":"asr-whisper","mode":"fallback","engine":"none","model":"large-v3","device":"auto"}
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | GET status | find_spec whisper | mode |
| 2 | JSON | env-конфиг | статус ASR |

---

## 6. POST /asr/transcribe

### Общая информация
- **Название:** Транскрипция медиафайла.
- **Назначение:** превратить аудио/видео в текст и (опц.) сохранить `transcripts`.
- **Для кого:** аналитик / пайплайн.
- **Где расположен:** `POST /api/asr/transcribe` — `routers/asr.py:45-71`; провайдер — `providers/asr.py:135-277`.

### Бизнес-логика
[ФАКТ] Stage 1-2 пайплайна (Speech→ASR). Реальная транскрипция через faster-whisper (приоритет) → openai-whisper → graceful fallback (пустой транскрипт) (`providers/asr.py:146-156`). Сегменты с confidence из avg_logprob (`providers/asr.py:280-291`).

### Пошаговый сценарий
1. Пользователь шлёт `{media_path, video_id?, persist=true}`.
   - Проверка: `media_path` существует на диске; иначе HTTP 400 `{status:"error"}` (`asr.py:48-55`).
2. `asr_provider.transcribe(media_path)`:
   - faster-whisper: `WhisperModel(model, device, compute_type=int8)`, `transcribe(beam_size=5)` (`providers/asr.py:159-220`).
   - Фолбэк на openai-whisper если faster нет/упал (`asr.py providers:151-156`).
   - Если движков нет → `mode:"fallback"`, endpoint возвращает `status:"fallback"` HTTP 200 (`asr.py:59-65`).
3. При `persist=true` и успехе — `_persist` пишет `Transcript(video_id, engine, language, transcript, segments, confidence)` (`asr.py:74-96`).
4. Возврат `{status:"ok", transcript_id, transcript, segments, confidence, engine, language, mode}`.

### Техническая реализация
- **API:** `POST /api/asr/transcribe`.
- **Тело (Pydantic `TranscribeRequest`):** `media_path:str`, `video_id:str|None`, `persist:bool=True` (`asr.py:26-29`).
- **Ответ:** `ok` (с `transcript_id`) или `fallback`; при отсутствии файла — `error` HTTP 400.
- **Валидации:** Pydantic-типы + ручная проверка `os.path.exists` (`asr.py:48`).
- **Таблицы:** запись `transcripts` (`models_perception.py:26-42`); FK `video_id → videos.id` (nullable).
- **Очереди:** нет (endpoint синхронный); ASR извлечение аудио — `extract_audio` через ffmpeg (`providers/asr.py:51-109`) — вызывается upstream, не в этом endpoint [ФАКТ: transcribe принимает media_path напрямую].
- **События:** `capabilities.record("asr-whisper", real|fallback, ...)` (`providers/asr.py:124-132`, `208-212`, `269`).
- **Интеграции:** faster-whisper (CTranslate2) / openai-whisper, ffmpeg (для extract_audio).

### Sequence Diagram
Пользователь -> POST /api/asr/transcribe {media_path} -> asr.transcribe() -> [exists check] -> asr_provider.transcribe -> faster_whisper|whisper|fallback -> (persist) INSERT transcripts -> JSON -> Пользователь.

### Состояния
- Начальное: файл есть/нет.
- Промежуточные: загрузка модели, декодирование сегментов.
- Конечное: `ok`(+transcript_id), `fallback`, `error`(400).

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| media_path не найден | пустой/несуществующий путь | `status:"error"` HTTP 400 | передать корректный путь |
| Нет ASR-движка | не установлен whisper | `status:"fallback"` HTTP 200, пустой текст | установить faster-whisper |
| Модель не загрузилась | нет весов/устройство | provider возвращает None → fallback | проверить `WHISPER_MODEL/DEVICE` |
| Сбой декода | битый файл | warning, None → fallback | проверить медиа |
| Сбой записи | БД | rollback, `transcript_id:null`, ответ `ok` | проверить таблицу `transcripts` |

### Права доступа
[ФАКТ] Без route-guard. [ПРЕДПОЛОЖЕНИЕ] Принимает произвольный `media_path` с файловой системы — потенциальный path-traversal/информационный риск (нет sandbox-проверки каталога).

### Edge Cases
- Пустой транскрипт (тишина) → `transcript:""`, confidence 0.
- `persist=true` без `video_id` → строка с `video_id=null` (модель допускает nullable).
- Конкурентные вызовы пишут отдельные строки.
- Деградация: без движка — детерминированный пустой fallback, downstream-пайплайн использует уже сохранённый `video.transcript` (`pipeline.transcribe`, `pipeline.py:79-81`).

### Пример
```
POST /api/asr/transcribe {"media_path":"/data/v1.mp4","video_id":"vid-1","persist":true}
(faster-whisper установлен)
→ {"status":"ok","transcript_id":5,"transcript":"гарантированный доход ...",
   "segments":[{"start":0.0,"end":3.2,"text":"...","confidence":0.91}],
   "confidence":0.89,"engine":"faster-whisper:large-v3","language":"ru","mode":"real"}
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | POST с media_path | exists check | продолжить/400 |
| 2 | — | whisper transcribe | сегменты+текст |
| 3 | persist | INSERT transcripts | transcript_id |

---

## 7. GET /ner/status

### Общая информация
- **Название:** Статус NER-провайдера.
- **Назначение:** показать активные слои извлечения сущностей.
- **Для кого:** аналитик/админ.
- **Где расположен:** `GET /api/ner/status` — `routers/ner.py:30-44`; mode — `providers/ner.py:51-59`.

### Бизнес-логика
[ФАКТ] Сообщает, какие слои доступны: spaCy, phonenumbers, stdnum, LLM (Anthropic). `mode=real`, если есть spaCy ИЛИ (ANTHROPIC_API_KEY+anthropic); валидированный regex-слой работает всегда, но сам по себе даёт `fallback` (`providers/ner.py:51-59`).

### Пошаговый сценарий
1. `GET /api/ner/status` → `{provider:"ner-spacy", mode, layers:{spacy, spacy_model, phonenumbers, stdnum, llm}}` (`ner.py:33-44`).

### Техническая реализация
- **API:** `GET /api/ner/status`. Тело: нет.
- **Ответ:** см. выше; `llm = bool(ANTHROPIC_API_KEY) AND has_module("anthropic")` (`ner.py:42`).
- **БД/очереди/события:** нет.
- **Интеграции:** spaCy (`SPACY_MODEL=en_core_web_sm`), phonenumbers, python-stdnum, Anthropic LLM.

### Sequence Diagram
Пользователь -> GET /api/ner/status -> ner.status() -> ner_provider.mode()+has_module checks -> JSON -> Пользователь.

### Состояния
- Конечное: `real` / `fallback`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| — | детерминирован | 200 | — |

### Права доступа
[ФАКТ] Без route-guard.

### Edge Cases
- Без spaCy и без LLM → `mode:"fallback"` (но regex-слой всё равно работает в `/ner/extract`).

### Пример
```
GET /api/ner/status
→ {"provider":"ner-spacy","mode":"fallback","layers":{"spacy":false,
   "spacy_model":"en_core_web_sm","phonenumbers":true,"stdnum":true,"llm":false}}
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | GET status | has_module по слоям | layers-карта |

---

## 8. POST /ner/extract

### Общая информация
- **Название:** Извлечение сущностей из текста.
- **Назначение:** найти идентификаторы (кошельки, IBAN, телефоны, email, telegram, домены, карты, person/org/gpe), опц. сохранить и связать с кейсом.
- **Для кого:** аналитик / пайплайн.
- **Где расположен:** `POST /api/ner/extract` — `routers/ner.py:47-65`; провайдер — `providers/ner.py:65-105`, `568-639`.

### Бизнес-логика
[ФАКТ] Stage 5 пайплайна. Три слоя: (1) валидированный regex (телефон→E.164 через phonenumbers; IBAN→mod-97; карта→Luhn; ETH/TRON/BTC-кошельки; email; telegram; домены) — всегда; (2) spaCy PERSON/ORG/GPE — опц.; (3) LLM — опц. Дедуп по (type, value), приоритет regex>spacy>llm (`providers/ner.py:108-122`). При `persist+case_id` — upsert `Entity` + связь `CaseEntity` с базовым риском по типу (`providers/ner.py:553-639`).

### Пошаговый сценарий
1. `POST /api/ner/extract {text, case_id?, persist=false}`.
   - Пустой text → `{status:"ok", entities:[], count:0, mode}` (`ner.py:50-51`).
2. `ner_provider.extract_entities(text)` прогоняет 3 слоя, дедуп, сортировка по span (`providers/ner.py:65-105`).
3. Если `persist AND case_id` → `create_relationships(db, case_id, entities)`:
   - upsert `Entity(type,value,risk=_BASE_RISK,first/last_seen)`; link `CaseEntity(case_id,entity_id,timestamp_seconds=0)`; `db.commit()` (`providers/ner.py:585-630`).
4. Возврат `{status:"ok", mode, entities, count, persistence?}`.

### Техническая реализация
- **API:** `POST /api/ner/extract`.
- **Тело (Pydantic `ExtractRequest`):** `text:str`, `case_id:str|None`, `persist:bool=False` (`ner.py:24-27`).
- **Ответ:** `{status, mode, entities:[{type,value,span,source,chain?}], count, persistence:{created,linked,entity_ids,status}?}`.
- **Валидации:** Pydantic + ручная проверка пустоты; внутренние валидаторы Luhn/mod-97/phonenumbers (`providers/ner.py:408-466`).
- **Бизнес-правила:** precedence-подавление вложенных спанов (`providers/ner.py:294-339`); `NER_MAX_CHARS=100000` для spaCy (`providers/ner.py:168`); LLM включается флагом `NER_USE_LLM` (default true) + ключ (`providers/ner.py:198-202`).
- **Таблицы:** `entities`, `case_entities` (запись при persist) [ФАКТ: модели импортируются из `app.models`].
- **Очереди:** нет.
- **События:** `capabilities.record` для слоёв; audit — глобальный middleware.
- **Интеграции:** spaCy, phonenumbers, python-stdnum, `app.providers.llm` (Anthropic).

### Sequence Diagram
Пользователь -> POST /api/ner/extract {text} -> ner.extract() -> ner_provider.extract_entities (regex + spaCy? + LLM?) -> dedupe -> (persist) create_relationships: upsert Entity + CaseEntity (Postgres) -> JSON -> Пользователь.

### Состояния
- Начальное: текст пустой/непустой.
- Промежуточные: regex → spaCy → LLM → dedupe → (persist).
- Конечное: `ok` (+persistence), либо persistence `error`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| Пустой text | нет данных | `ok`, entities:[] (200) | передать текст |
| spaCy недоступен | нет пакета/модели | `record fallback`, слой пропущен | установить spaCy |
| LLM-сбой | сеть/ключ | `log info`, [] (не фатально) | проверить ANTHROPIC_API_KEY |
| Сбой persist | БД/импорт моделей | rollback, `persistence.status:"error"` (200) | проверить таблицы |

### Права доступа
[ФАКТ] Без route-guard.

### Edge Cases
- `persist=true` без `case_id` → сохранения нет (условие `req.persist AND req.case_id`) (`ner.py:61`).
- Повторный extract того же текста → Entity не дублируется (upsert по type+value), `last_seen` обновляется.
- Спаны LLM без span → попытка `text.find(value)` (`providers/ner.py:235-237`).
- Деградация: без spaCy/LLM работает только regex (mode `fallback`, но сущности возвращаются).

### Пример
```
POST /api/ner/extract {"text":"Пиши @cryptopump, кошелёк 0x52908400098527886E0F7030069857D2E4169EE7","case_id":"case-7","persist":true}
→ {"status":"ok","mode":"fallback","count":2,
   "entities":[{"type":"telegram","value":"@cryptopump","span":[5,16],"source":"regex"},
               {"type":"wallet","value":"0x5290...EE7","span":[26,68],"source":"regex","chain":"ETH"}],
   "persistence":{"created":2,"linked":2,"entity_ids":["..."],"status":"ok"}}
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | POST text | проверка пустоты | продолжить/пусто |
| 2 | — | 3-слойная экстракция + dedupe | список сущностей |
| 3 | persist+case_id | upsert Entity/CaseEntity | persistence-отчёт |

---

## 9. POST /faces/search

### Общая информация
- **Название:** Поиск похожих лиц.
- **Назначение:** косинусный поиск ближайших лиц по эмбеддингу или по лицам кейса.
- **Для кого:** аналитик (атрибуция/связывание).
- **Где расположен:** `POST /api/faces/search` — `routers/faces.py:56-141`.

### Бизнес-логика
[ФАКТ] Идентификация повторного появления одного лица в разных кейсах. Запрос: либо явный `embedding`, либо `case_id` (усреднение эмбеддингов лиц кейса в центроид). Косинусное сходство через numpy против всех `faces` (исключая лица того же кейса при поиске по case_id) (`faces.py:40-53`, `104-136`).

### Пошаговый сценарий
1. `POST /api/faces/search {embedding? | case_id?, top_k=10, min_similarity=0.0}`.
   - Capability: нет numpy → `{status:"disabled"}` (200) (`faces.py:58-63`).
2. Резолв запроса:
   - `embedding` задан → используется напрямую; иначе по `case_id` берутся `FaceRecord.embedding`, усредняются (`faces.py:69-95`).
   - Нет ни того ни другого → `{status:"error", reason:"provide either 'embedding' or 'case_id'"}` (`faces.py:71-75`).
3. Кандидаты: все `FaceRecord` с эмбеддингом нужной длины, не из исключённого кейса (`faces.py:104-111`).
4. `_cosine_matrix` → фильтр по `min_similarity` → сортировка desc → top_k (`faces.py:120-141`).
5. Возврат `{status:"ok", count, results:[{face_id, case_id, similarity, det_score, bbox}]}`.

### Техническая реализация
- **API:** `POST /api/faces/search`.
- **Тело (Pydantic `FaceSearchRequest`):** `embedding:list[float]|None`, `case_id:str|None`, `top_k:int(1..200)=10`, `min_similarity:float(-1..1)=0.0` (`faces.py:29-37`).
- **Ответ:** `disabled` / `error` / `ok` варианты (всегда HTTP 200).
- **Валидации:** Pydantic `ge/le` на top_k и min_similarity; ручная — наличие numpy, наличие query, длина эмбеддингов.
- **Бизнес-правила:** деление на ноль → similarity 0 (`faces.py:49-52`); исключение лиц того же кейса (`exclude_case`).
- **Таблицы:** чтение `faces` (`models_detection.py:36-50`), эмбеддинг 512-d (буффало_l) хранится как JSON.
- **Очереди/события:** нет.
- **Интеграции:** numpy (поиск); InsightFace (для детекции/наполнения `faces`, провайдер `providers/faces.py:30-149`, mode `real` при insightface+onnxruntime).

### Sequence Diagram
Пользователь -> POST /api/faces/search -> search_faces() -> [numpy check] -> (case_id) SELECT faces WHERE case_id -> centroid -> SELECT all faces -> _cosine_matrix(numpy) -> sort/top_k -> JSON -> Пользователь.

### Состояния
- Начальное: numpy есть/нет; эмбеддинги в БД есть/нет.
- Промежуточные: резолв query, расчёт сходств.
- Конечное: `ok`(results), `disabled`, `error`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| numpy не установлен | capability | `status:"disabled"` (200) | установить numpy |
| Нет embedding и case_id | неверный запрос | `status:"error"` (200) | передать один из параметров |
| У кейса нет лиц | эмбеддингов нет | `status:"ok", results:[]` (200) | прогнать детекцию лиц |
| Нет сопоставимых лиц | пустой store/разн. размерность | `status:"ok", results:[]` (200) | наполнить `faces` |
| Пустой query-эмбеддинг | вырожденный вход | `status:"error"` (200) | передать валидный вектор |

### Права доступа
[ФАКТ] Без route-guard.

### Edge Cases
- Разная размерность эмбеддингов → кандидат отфильтровывается (`len == len(query)`).
- Все similarity ниже `min_similarity` → пустой результат.
- `count` считается уже после среза top_k (`faces.py:139`).
- Конкурентность: только чтение — безопасно.
- Деградация: детекция лиц `disabled` без insightface, но поиск работает по уже сохранённым эмбеддингам (numpy достаточно).

### Пример
```
POST /api/faces/search {"case_id":"case-7","top_k":3,"min_similarity":0.5}
→ {"status":"ok","count":2,"results":[
    {"face_id":11,"case_id":"case-3","similarity":0.812345,"det_score":0.99,"bbox":[10,20,80,80]},
    {"face_id":22,"case_id":"case-9","similarity":0.634210,"det_score":0.97,"bbox":[12,18,76,82]}]}
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | POST search | numpy check | продолжить/disabled |
| 2 | case_id/embedding | резолв query (центроид) | вектор запроса |
| 3 | — | косинус против faces | ранжированный список |
| 4 | JSON | top_k+фильтр | похожие лица |

---

## 10. GET /threats

### Общая информация
- **Название:** Центр угроз (Threat Intelligence).
- **Назначение:** агрегировать формирующиеся схемы, новые/быстрорастущие кампании и трендовые ключевые слова.
- **Для кого:** аналитик/руководитель SOC.
- **Где расположен:** `GET /api/threats` — `routers/threats.py:21-94`; страница `frontend/app/threats/page.tsx`.

### Бизнес-логика
[ФАКТ] Оперативная сводка ландшафта мошенничества: динамика категорий (recent ≤14д vs prior), новые кампании (по `first_seen`), трендовые слова из транскриптов недавних кейсов, «быстрорастущие» = top по `risk * reach^0.4` (`threats.py:27-87`).

### Пошаговый сценарий
1. Страница `ThreatsPage` загружается; `useApi("/threats")` + `/accounts` + `/entities?type=telegram` (`page.tsx:82-88`).
2. Backend `GET /api/threats`:
   - Загружает все `Case`, `Video`, `Campaign` (`threats.py:23-24`, `57`).
   - Разбивает кейсы на recent/prior по `latest - 14д`; считает рост по категориям (`threats.py:27-54`).
   - new_campaigns: 5 последних по `first_seen` (`threats.py:57-65`).
   - trending: слова ≥4 букв из транскриптов недавних видео минус STOPWORDS, top-18 (`threats.py:68-78`).
   - rapidly_growing: top-5 по `risk*reach^0.4` (`threats.py:81-87`).
3. Frontend строит SOC-плитки (растущие категории, новые угрозы/24ч, аккаунты риск≥70, telegram риск≥70) и списки (`page.tsx:101-136`).

### Техническая реализация
- **API:** `GET /api/threats`. Тело: нет.
- **Ответ:** `{emerging_scams:[{category,recent,prior,growth_pct,summary}], new_campaigns:[...], trending_keywords:[{keyword,count}], rapidly_growing:[...]}` (`threats.py:89-94`).
- **Валидации:** нет.
- **Таблицы:** чтение `cases`, `videos`, `campaigns` (`models.py`).
- **Очереди/события:** нет.
- **Интеграции:** нет; «ИИ-сводки» это шаблонные строки `_threat_summary` (`threats.py:106-114`), не вызов LLM [ФАКТ].

### Sequence Diagram
Пользователь -> /threats (Next.js) -> useApi GET /api/threats -> threats() -> SELECT cases/videos/campaigns -> агрегация (Counter, growth) -> JSON -> рендер плиток/списков -> Пользователь.

### Состояния
- Начальное: loading (Skeleton).
- Промежуточные: данные пришли / error (`ErrorState`).
- Конечное: отрисованы плитки и панели; пустые → `noData`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| API недоступен | сеть/бэкенд | `ErrorState` на странице | повторить/проверить бэкенд |
| Нет кейсов | пустая БД | `emerging:[]`, `latest=None` | наполнить данными |
| Деление на ноль (prior=0) | новая категория | `growth = recent*100.0` (защита) | — |

### Права доступа
[ФАКТ] Без route-guard на backend. Frontend — клиентская страница без явной проверки роли в коде.

### Edge Cases
- Все кейсы старше 14д → `cat_recent` пуст, trending пуст.
- Видео без транскрипта (`v.transcript`) — `re.findall` по `None` упадёт? [ПРЕДПОЛОЖЕНИЕ: `transcript` ненулевой default в модели Video, иначе AttributeError]. `videos.get(c.video_id)` может вернуть None → пропуск (`threats.py:72-74`).
- `fresh24h` fallback: если за 24ч пусто — показываются 3 последних (`page.tsx:92-96`).

### Пример
```
GET /api/threats
→ {"emerging_scams":[{"category":"Crypto Scam","recent":6,"prior":2,"growth_pct":200.0,
     "summary":"Активность категории «Криптомошенничество» резко растёт (+200% ...)"}],
   "new_campaigns":[{"id":"camp-1","name":"Aviator Predictor","category":"Illegal Gambling","risk":88,...}],
   "trending_keywords":[{"keyword":"profit","count":9},...],
   "rapidly_growing":[{"id":"camp-1","name":"...","risk":88,"reach":120000}]}
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Открыть /threats | useApi /threats,/accounts,/entities | загрузка |
| 2 | — | агрегация по cases/campaigns | сводка |
| 3 | смотрит панели | рендер плиток/списков | оперативная картина |

---

## 11. GET /videos

### Общая информация
- **Название:** Список видео.
- **Назначение:** постраничный список видео с привязкой к кейсу и риск-оценкой.
- **Для кого:** аналитик.
- **Где расположен:** `GET /api/videos` — `routers/videos.py:13-34`.

### Бизнес-логика
[ФАКТ] Реестр собранных видео для ручной навигации/реанализа. Для каждого видео подтягивает связанный кейс (`Case.video_id`) и аккаунт-автора (`videos.py:22-33`).

### Пошаговый сценарий
1. `GET /api/videos?page=1&page_size=30`.
   - Backend: `count()` + пагинированная выборка по `publish_date desc` (`videos.py:15-19`).
   - Для каждого видео: `one_or_none()` кейса, `db.get(Account)` (`videos.py:21-23`).
   - Возврат `{total, page, page_size, items:[{id,title,platform,views,publish_date,thumbnail_color,duration_seconds,analysis_status,author,case_id,risk_score}]}`.

### Техническая реализация
- **API:** `GET /api/videos`. Query: `page=1`, `page_size=30`.
- **Ответ:** см. выше; `risk_score = case.risk_score` или null (`videos.py:32`).
- **Валидации:** нет (page/page_size не валидируются — отрицательные значения дадут странный offset) [ПРЕДПОЛОЖЕНИЕ — потенциальный недочёт].
- **Таблицы:** `videos`, `cases`, `accounts`.
- **Очереди/события:** нет.

### Sequence Diagram
Пользователь -> GET /api/videos -> list_videos() -> SELECT videos ORDER BY publish_date LIMIT/OFFSET -> per-video SELECT case+account -> JSON -> Пользователь.

### Состояния
- Конечное: страница со списком (возможно пустая).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Пустая страница | page за пределом | `items:[]`, total корректен | уменьшить page |
| N+1 запросы | по 2 запроса на видео | работает, но неэффективно | [ПРЕДПОЛОЖЕНИЕ: оптимизировать join |

### Права доступа
[ФАКТ] Без route-guard.

### Edge Cases
- Видео без кейса → `case_id:null, risk_score:null`.
- Видео без аккаунта → `author:""`.
- N+1: на каждое видео — отдельные запросы кейса и аккаунта.

### Пример
```
GET /api/videos?page=1&page_size=2
→ {"total":120,"page":1,"page_size":2,"items":[
   {"id":"vid-1","title":"Aviator x1000","platform":"telegram","views":120000,
    "publish_date":"2026-06-10T...","thumbnail_color":"#a33","duration_seconds":45,
    "analysis_status":"done","author":"luckyaviator","case_id":"case-7","risk_score":88.0}]}
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | GET videos | count+paginate | срез видео |
| 2 | — | join case+account | обогащённые items |

---

## 12. POST /videos/{video_id}/reanalyze

### Общая информация
- **Название:** Повторный анализ видео.
- **Назначение:** поставить в очередь Celery-задачу полного реанализа видео.
- **Для кого:** аналитик.
- **Где расположен:** `POST /api/videos/{video_id}/reanalyze` — `videos.py:37-48`; задача — `tasks.analyze_video` (`tasks.py:19-64`).

### Бизнес-логика
[ФАКТ] Запускает весь пайплайн заново (Speech→ASR→OCR→Detection→NER→Risk→Case) и перезаписывает поля кейса. Используется после изменения правил/весов/лексиконов или при подозрении на устаревшую оценку.

### Пошаговый сценарий
1. `POST /api/videos/{video_id}/reanalyze`.
   - Backend: `db.get(Video)`; нет → HTTP 404 `"Video not found"` (`videos.py:39-41`).
   - `analyze_video.delay(video_id)` — постановка в Celery; возврат `{status:"queued", task_id, video_id}` (`videos.py:42-46`).
   - При недоступном брокере — `try/except` → `{status:"enqueue_failed", detail}` (`videos.py:47-48`).
2. Воркер `analyze_video`:
   - `analyze({id,title,transcript,duration,views,author})` (`tasks.py:28-37`).
   - Внутри пайплайна: `detect_category` → timeline → OCR(mock) → objects(mock) → `extract_entities` (реальный NER при наличии) → subtitles → audio markers → indicators → `score_case` → нарратив (`pipeline.py:240-318`).
   - Обновляет `Case`: risk_score, confidence, category, severity, priority, summary, verdict, risk_speech/ocr/visual/metadata/network, timeline, ocr_evidence, detected_objects, risk_factors, recommendations; `commit` (`tasks.py:43-60`).
   - Возврат `{status:"ok", video_id, risk_score}`.

### Техническая реализация
- **API:** `POST /api/videos/{video_id}/reanalyze`.
- **Тело:** нет (path-param).
- **Ответ (endpoint):** `{status:"queued", task_id, video_id}` либо `enqueue_failed`; 404 если видео нет.
- **Валидации:** наличие видео.
- **Бизнес-правила:** в задаче — `no_case` если у видео нет кейса (анализ не сохраняется) (`tasks.py:39-41`); риск-движок использует runtime-веса из AppSetting (применяются на старте, `main.py:151-168`).
- **Таблицы:** чтение `videos`; чтение/запись `cases`.
- **Очереди (Celery):** `app.tasks.analyze_video` через `celery_app.celery`.
- **События:** `logger.info` о реанализе (`tasks.py:61`); audit — глобальный middleware.
- **Интеграции:** реальный NER (`pipeline.extract_entities` → `providers.ner`); OCR/objects/ASR/audio в пайплайне — детерминированные mock-функции (`pipeline.py:120-194`), не реальные провайдеры [ФАКТ — важно: путь reanalyze НЕ дергает реальные ASR/OCR/YOLO/InsightFace провайдеры, кроме NER].

### Sequence Diagram
Пользователь -> POST /api/videos/{id}/reanalyze -> reanalyze() -> db.get(Video) -> analyze_video.delay() (Celery/Redis) -> [worker] analyze(pipeline) -> extract_entities(real NER) -> score_case -> UPDATE cases -> {status:ok} ; endpoint сразу -> {status:queued, task_id} -> Пользователь.

### Состояния
- Начальное: видео есть/нет; брокер доступен/нет.
- Промежуточные: `queued` → (асинхронно) обработка воркером.
- Конечное (задача): `ok` / `not_found` / `no_case`.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| Видео не найдено | неверный id | HTTP 404 | проверить id |
| Брокер недоступен | Redis/Celery down | `enqueue_failed` (200) | поднять Redis/worker |
| У видео нет кейса | задача `no_case` | анализ не сохраняется | создать кейс/проверить связку |
| Сбой пайплайна | исключение в analyze | задача упадёт (Celery retry/ошибка) | лог `amw.tasks` |

### Права доступа
[ФАКТ] Без route-guard. [ПРЕДПОЛОЖЕНИЕ] По смыслу — аналитик+; сейчас доступно всем за глобальным middleware.

### Edge Cases
- Видео без кейса → реанализ выполнится, но результат не сохранится (`no_case`).
- Конкурентные reanalyze одного видео → несколько задач, последний commit выигрывает (нет блокировки).
- Без брокера в dev → `enqueue_failed`, без падения.
- NER недоступен → fallback на regex внутри `pipeline.extract_entities` (`pipeline.py:224-234`).

### Пример
```
POST /api/videos/vid-1/reanalyze
→ {"status":"queued","task_id":"b1f2-...","video_id":"vid-1"}
# worker:
→ {"status":"ok","video_id":"vid-1","risk_score":86.4}
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | POST reanalyze | get Video | found/404 |
| 2 | — | analyze_video.delay | task_id (queued) |
| 3 | (worker) | pipeline.analyze | новые риск-поля |
| 4 | — | UPDATE cases | обновлённый кейс |

---

## Сводные наблюдения по домену (кросс-функциональные)

- [ФАКТ] **Реальные провайдеры vs пайплайн:** `POST /videos/{id}/reanalyze` (через `tasks.analyze_video` → `pipeline.analyze`) использует РЕАЛЬНЫЙ только NER (`pipeline.py:224-234`); ASR/OCR/objects/audio в пайплайне — детерминированные mock'и (`pipeline.py:79-81,120-194`). Реальные ASR/OCR/YOLO/InsightFace задействуются только через отдельные endpoints/провайдеры (`/asr/transcribe`, `providers/ocr.py`, `providers/detection.py`, `providers/faces.py`).
- [ФАКТ] **Таблицы домена:** `risk_scores` (запись в `/risk/score`), `transcripts` (`/asr/transcribe`), `entities`+`case_entities` (`/ner/extract` persist), `faces` (читается `/faces/search`, наполняется `providers/faces`), `detections`/`ocr_results` (объявлены в `models_detection.py`/`models_ocr.py`, но в перечисленных endpoints прямой записи нет — наполняются другими частями системы [ПРЕДПОЛОЖЕНИЕ]).
- [ФАКТ] **Capability-gating единообразно:** mode `real|fallback|disabled` через `capabilities.record`; ни один endpoint не отдаёт 500 из-за отсутствия модуля/ключа — graceful degrade.
- [ФАКТ] **Авторизация:** все 12 функционалов без per-route role-guard; единственная защита — опциональный глобальный middleware (`AUTH_ENABLED`). В dev (`AUTH_ENABLED=false`) — синтетический admin. Это означает, что обучение модели (`/risk/train`), реанализ и приём произвольного `media_path` в `/asr/transcribe` доступны без проверки роли — [ПРЕДПОЛОЖЕНИЕ: зона риска авторизации/безопасности].

Релевантные файлы: `/var/www/ai-media-watch/backend/app/routers/{risk,asr,ner,faces,threats,videos}.py`, `/var/www/ai-media-watch/backend/app/{risk_engine,pipeline,tasks,capabilities}.py`, `/var/www/ai-media-watch/backend/app/ml/risk_model.py`, `/var/www/ai-media-watch/backend/app/providers/{asr,ner,faces,detection,ocr}.py`, `/var/www/ai-media-watch/backend/app/models_{ml,perception,detection,ocr}.py`, `/var/www/ai-media-watch/frontend/app/threats/page.tsx`, `/var/www/ai-media-watch/backend/app/main.py`.


---

## Домен: Гео-разведка (IP/домен/телефон → юрисдикция)

Домен охватывает три endpoint'а под префиксом `/api`: агрегирующий `GET /geo` (тепловая карта кейсов по городам/странам), резолвер `POST /geo/resolve` (идентификатор → координаты/юрисдикция) и пробу возможностей `GET /geo/capability`. Backend опирается на capability-gated провайдер `app/providers/geo.py` с тремя независимыми резолверами (телефон/IP/домен) и детерминированными фолбэками. Frontend-страница `frontend/app/geo/page.tsx` потребляет только `GET /geo`.

Важная архитектурная находка по всему домену: ни один из трёх endpoint'ов **не объявляет зависимости авторизации** (`Depends(require_role)`/`Depends(get_current_principal)` отсутствуют) — `backend/app/routers/geo.py:15-16`, `backend/app/routers/geo_intel.py:29-30`, `backend/app/routers/geo_intel.py:54-55`. Это [ФАКТ]. Контроль доступа возможен только на уровне глобального middleware (`AuditMiddleware`, rate-limiting), включаемого при `AUTH_ENABLED=true` — `backend/app/main.py:201-211`, `backend/app/security/__init__.py:24` [ФАКТ].

---

## Функционал 1 — `GET /geo` (агрегация кейсов на карту угроз)

### Общая информация
- **Название:** Карта угроз / гео-агрегация кейсов.
- **Назначение:** Собрать все кейсы с заполненной геопривязкой и вернуть три проекции: список городов (`cities`), список стран (`countries`), точки тепловой карты (`heatmap`).
- **Для кого (роль):** Аналитик (просмотр оперативной картины), руководитель/viewer (обзор распределения). В dev-режиме (`AUTH_ENABLED=false`) — синтетический admin (`backend/app/security/auth.py:33,260`) [ФАКТ]. Фактически — любой пользователь, т.к. зависимости авторизации нет [ФАКТ].
- **Где расположен:** Backend — `backend/app/routers/geo.py:15-60`; Frontend — `frontend/app/geo/page.tsx:29-178` (страница «Гео-разведка», заголовок `geo/page.tsx:39`).

### Бизнес-логика
- Решает задачу визуализации географического распределения инцидентов финансовой крим-разведки: где сосредоточены источники кейсов, какой средний риск по городу/стране, где критические инциденты.
- Используется при открытии дашборда «Гео-разведка» — единственный запрос страницы (`geo/page.tsx:30`) [ФАКТ].
- Поддерживает процессы: приоритизация регионов, выявление очагов (страница показывает «очагов: N», `geo/page.tsx:43`), визуальная корреляция критичности и плотности.

### Пошаговый сценарий
1. **Пользователь** открывает `/geo`. **Интерфейс:** рендерится `PageHeader` + скелетоны (`geo/page.tsx:38-58`). **Frontend:** хук `useApi<GeoData>("/geo")` (`geo/page.tsx:30`) делает `GET /backend/api/geo` с `cache: "no-store"` и `authHeaders()` (`frontend/lib/api.ts:8,28`) [ФАКТ].
2. **Backend:** `geo()` получает сессию через `Depends(get_db)` и выполняет `db.query(Case).all()` (`geo.py:16-17`) — **загружает ВСЕ кейсы целиком, без пагинации/фильтра** [ФАКТ].
3. **Backend:** итерация по кейсам. Кейсы без `c.city` пропускаются (`geo.py:23-24`). Для остальных: накапливается `count`, `risk_sum`, счётчик `critical` (если `severity == "critical"`, `geo.py:30-33`); параллельно агрегация по странам в `defaultdict` (`geo.py:35-37`).
4. **Backend:** вычисляет `avg_risk = round(risk_sum/count, 1)` по городам и странам, удаляет `risk_sum`, сортирует по `count` убыв. (`geo.py:39-52`).
5. **Backend:** строит `heatmap` — по точке на каждый кейс с городом, `weight = round(risk_score/100, 2)` (`geo.py:55-58`).
6. **Backend:** возвращает `{"cities", "countries", "heatmap"}` (`geo.py:60`).
7. **Frontend:** считает `maxCount`/`maxCountry` для нормировки (`geo/page.tsx:33-34`), проецирует lat/lng в SVG равнопромежуточной проекцией `project()` (`geo/page.tsx:23-27`), рисует graticule, тепловые градиенты, маркеры городов (радиус ∝ count, цвет = `riskColor(avg_risk)`), пульсацию для городов с `critical>0` (`geo/page.tsx:60-104`). Боковые панели — топ-8 стран и топ-6 городов (`geo/page.tsx:129,158`).

- **Передаваемые данные:** запрос — без тела/параметров. Ответ — три массива.
- **Сохраняемые данные:** никаких; endpoint read-only [ФАКТ].
- **Проверки:** только `if not c.city` (`geo.py:23`) [ФАКТ].
- **Ограничения:** нет лимита на число кейсов; нет фильтра по статусу/архиву — берутся все.

### Техническая реализация
- **API:** `GET /api/geo`.
- **Тело запроса:** отсутствует.
- **Структура ответа:**
  - `cities[]`: `{city, country, lat, lng, count, critical, avg_risk}` (`geo.py:25-43`).
  - `countries[]`: `{country, count, avg_risk}` (`geo.py:48-51`).
  - `heatmap[]`: `{lat, lng, weight}` (`geo.py:56`).
- **Валидации (Pydantic):** нет — endpoint без request-модели и без `response_model` [ФАКТ].
- **Бизнес-правила:** пропуск кейсов без города; `avg_risk` округляется до 0.1; `weight` = risk/100.
- **Таблицы/модели БД:** `Case` (`backend/app/models.py:97`), поля `city, country, latitude, longitude, risk_score, severity` (`models.py:137-140,103,108`) [ФАКТ]. Таблица `entities` в этом endpoint **не используется** [ФАКТ].
- **Очереди (Celery):** нет.
- **События (audit):** на уровне роутера нет; запрос проходит через `AuditMiddleware`, если включён (`main.py:208`) [ПРЕДПОЛОЖЕНИЕ — middleware пишет аудит по всем запросам].
- **Интеграции:** нет (OpenAI/Neo4j/коллекторы не задействованы).

### Sequence Diagram
```
Пользователь -> Браузер(/geo) : открывает страницу
Браузер -> Frontend(GeoPage) : mount, useApi("/geo")
Frontend -> Backend(GET /api/geo) : fetch no-store + authHeaders
Backend -> get_db : сессия
Backend -> Postgres : SELECT * FROM cases
Postgres --> Backend : строки Case
Backend -> Backend : агрегация city/country/heatmap
Backend --> Frontend : {cities, countries, heatmap}
Frontend -> Frontend : project(lat,lng), riskColor()
Frontend --> Пользователь : SVG-карта + панели
```

### Состояния
- **Начальное:** `loading=true`, скелетоны (`geo/page.tsx:56-57,127-128,156-157`).
- **Промежуточные:** запрос выполняется; при наведении на маркер `hover` устанавливается, показывается тултип (`geo/page.tsx:31,106-115`).
- **Конечное:** данные отрисованы; либо `ErrorState` при ошибке (`geo/page.tsx:47`).

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| `error` в `useApi` (любой не-2xx) | Backend недоступен/500, сеть | `ErrorState` с текстом, карта не рендерится (`geo/page.tsx:47`) | Проверить backend/сеть; повтор через перезагрузку |
| Пустой результат (нет кейсов с городом) | БД пуста или у кейсов пустой `city` | `cities/countries/heatmap = []`, «очагов: 0» (`geo/page.tsx:43`), `Math.max(..., 1)` защищает от деления | Заполнить геоданные кейсов |
| `risk_score` отсутствует/None | Теоретически | default=0.0 в модели (`models.py:103`), деление безопасно | — |
| 500 при `db.query` | Падение Postgres | FastAPI вернёт 500 → frontend `ErrorState` | Восстановить БД |

Кодов HTTP роутер явно не задаёт — по умолчанию 200; исключения → 500.

### Права доступа
- Зависимости авторизации **нет** (`geo.py:15`) [ФАКТ]. При `AUTH_ENABLED=false` запрос анонимен (синтетический admin как принцип, но он не запрашивается). При `AUTH_ENABLED=true` доступ ограничивается только глобальным rate-limit/audit middleware, **не** ролью [ФАКТ/ПРЕДПОЛОЖЕНИЕ по отсутствию dependency].
- Рекомендация: read-only данные подходят для viewer/analyst/admin.

### Edge Cases
- **Пустые данные:** массивы пустые; UI устойчив (`Math.max(...,1)`).
- **Некорректные данные:** `latitude/longitude=0.0` (default) для кейса с непустым `city` → точка ляжет в (0,0) у берегов Африки [ПРЕДПОЛОЖЕНИЕ по `models.py:139-140`].
- **Потеря соединения:** `useApi` → `error`.
- **Дубликаты:** агрегация по ключу `city`/`country` объединяет; два города-тёзки в разных странах схлопнутся в одну запись (ключ только `c.city`, `geo.py:25`) — потенциальная коллизия [ФАКТ].
- **Конкурентные действия:** read-only, конфликтов нет.
- **Деградация capability:** не зависит от ключей/модулей — чистый SQL-агрегат.

### Пример
БД: 3 кейса — Алматы (KZ, risk 80, critical), Алматы (KZ, risk 60), Москва (RU, risk 40).
Ответ:
```json
{
  "cities": [
    {"city":"Алматы","country":"KZ","lat":43.2,"lng":76.9,"count":2,"critical":1,"avg_risk":70.0},
    {"city":"Москва","country":"RU","lat":55.7,"lng":37.6,"count":1,"critical":0,"avg_risk":40.0}
  ],
  "countries":[{"country":"KZ","count":2,"avg_risk":70.0},{"country":"RU","count":1,"avg_risk":40.0}],
  "heatmap":[{"lat":43.2,"lng":76.9,"weight":0.8},{"lat":43.2,"lng":76.9,"weight":0.6},{"lat":55.7,"lng":37.6,"weight":0.4}]
}
```
UI: Алматы — крупный маркер с пульсацией (critical=1), цвет ~ риск 70.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Открыл `/geo` | `useApi("/geo")` → GET | Скелетоны |
| 2 | — | `SELECT * FROM cases`, агрегация | dict с 3 массивами |
| 3 | — | Frontend проецирует и красит | SVG-карта |
| 4 | Навёл на маркер | `setHover(city)` | Тултип с count/risk/critical |

---

## Функционал 2 — `POST /geo/resolve` (идентификатор → юрисдикция/координаты)

### Общая информация
- **Название:** Гео-резолвер идентификаторов.
- **Назначение:** По `{type, value}` (phone | ip | domain) вернуть приблизительные координаты, страну/код страны и регион; при недоступности возможности — graceful-ответ без 500.
- **Для кого (роль):** Аналитик/следователь, обогащающий сущности геопривязкой. Авторизация на endpoint не навешана (`geo_intel.py:29`) [ФАКТ].
- **Где расположен:** Backend — `backend/app/routers/geo_intel.py:29-51`; провайдер — `backend/app/providers/geo.py:412-421` (`resolve`) + `geocode_phone/ip/domain`. **Frontend-страницы, потребляющей этот endpoint, в `geo/page.tsx` нет** [ФАКТ] — `geo/page.tsx` обращается только к `/geo`.

### Бизнес-логика
- Решает атрибуцию: к какой юрисдикции относится телефон/IP/домен — ключевой шаг привязки сущности к стране и оценки трансграничного риска.
- Используется при обогащении сущностей (`entities`) и расследованиях. Архитектура capability-gated: телефон работает офлайн (REAL через `phonenumbers` + центроиды), IP — через MaxMind GeoLite2, домен — DNS A-запись + IP-геолокация.
- Контракт «никогда не 500»: недоступность → `{"status":"disabled"|"fallback","reason":...}` с HTTP 200 (`geo_intel.py:7-9,47-49`) [ФАКТ].

### Пошаговый сценарий
1. **Клиент** шлёт `POST /api/geo/resolve` с телом `{"type":"phone","value":"+7..."}`.
2. **Backend (Pydantic):** валидирует `ResolveRequest` — `type` и `value` обязательны (`geo_intel.py:24-27`). Отсутствие поля → 422 автоматически [ФАКТ].
3. **Backend:** нормализует `kind = type.lower().strip()`, `value` strip (`geo_intel.py:31-32`). Если `kind not in {phone,ip,domain}` → `{"status":"disabled","reason":...}` 200 (`geo_intel.py:34-39`). Если `value` пустой → disabled (`geo_intel.py:40-41`).
4. **Backend:** лениво импортирует `app.providers.geo`, вызывает `geo_provider.resolve(kind, value)` (`geo_intel.py:44-46`); диспетчер направляет в `geocode_phone/ip/domain` (`geo.py:412-421`).
5. **Провайдер (phone):** `_phone_region()` — пытается `phonenumbers.parse` → `region_code_for_number`; при отсутствии библиотеки/ошибке — fallback на таблицу calling-кодов `_CALLING_CODE_TO_REGION` (`geo.py:181-220`). Затем `_centroid_for(region)` из `region_centroids.json` (`geo.py:89-108,153`). `record()` фиксирует mode провайдера (`geo.py:168`).
6. **Провайдер (ip):** валидирует через `ipaddress.ip_address` (`geo.py:237`); требует `geoip2` + `GEOIP_DB_PATH` к существующему `.mmdb` (`geo.py:241-251`); `reader.city(ip)` (`geo.py:262`); при отсутствии city-координат — фолбэк на центроид страны (`geo.py:284-288`).
7. **Провайдер (domain):** `_normalize_host()` извлекает хост из URL/email (`geo.py:389-406`); требует `dnspython` (`geo.py:333`); резолвит A-запись с таймаутом `GEO_DNS_TIMEOUT` (default 5с, `geo.py:346-349`); затем `geocode_ip(ip)`, добавляет `host`/`resolved_ip`, source=`dnspython+geoip2` (`geo.py:381-386`).
8. **Backend:** оборачивает в `{"type", "value", "result": <dict>}` (`geo_intel.py:51`). Любое исключение провайдера → `{"status":"disabled","reason":"error: ..."}` 200 (`geo_intel.py:47-49`).

- **Сохраняемые данные:** никаких в БД; провайдер вызывает `record()` (in-memory реестр capabilities, `capabilities.py:48-55`) [ФАКТ].
- **Проверки:** тип в whitelist, непустой value, валидность IP, валидность хоста (regex `geo.py:404`).
- **Ограничения:** DNS-таймаут; центроиды только для регионов из bundled JSON; phone-фолбэк покрывает ~70 calling-кодов (`geo.py:57-70`).

### Техническая реализация
- **API:** `POST /api/geo/resolve`.
- **Тело запроса:** `{"type":"phone"|"ip"|"domain","value":"<str>"}` (`geo_intel.py:24-27`).
- **Структура ответа (успех):** `{"type":kind,"value":value,"result":{...}}`, где `result` имеет стабильную форму: `status` (`ok|fallback|disabled`), `lat`, `lng`, `country`, `country_code`, `region`, `kind`, `source`, плюс по случаям `reason`, `city`, `subdivision`, `host`, `resolved_ip` (`geo.py:27-31,169-178,295-306,381-386`).
- **Структура ответа (отказ роутера):** `{"status":"disabled","reason":...,"type":...}` — БЕЗ обёртки `result` (`geo_intel.py:35-41,49`) — асимметрия контракта [ФАКТ].
- **Валидации (Pydantic):** `ResolveRequest(type:str, value:str)` — оба `Field(...)` обязательны (`geo_intel.py:24-26`).
- **Бизнес-правила:** whitelist `_ALLOWED` (`geo_intel.py:21`); никогда не 500.
- **Таблицы/модели БД:** **не используются** — endpoint stateless [ФАКТ]. (Таблицы `entities`/`cases` домена этим endpoint не затрагиваются; привязка к сущности — на стороне вызывающего кода, который в этом домене отсутствует.)
- **Очереди (Celery):** нет.
- **События (audit):** только глобальный middleware при `AUTH_ENABLED=true` (`main.py:208`); `record()` в capability-реестр (`geo.py:140,155,168,242,...`).
- **Интеграции:** `phonenumbers` (офлайн), MaxMind GeoLite2 через `geoip2` (`GEOIP_DB_PATH`), `dnspython`. Все — ленивый импорт + `try/except ImportError`, модуль не падает (`geo.py:22-31`) [ФАКТ]. OpenAI/Neo4j не задействованы.

### Sequence Diagram
```
Клиент -> Backend(POST /api/geo/resolve) : {type, value}
Backend -> Pydantic(ResolveRequest) : валидация
Backend -> Backend : whitelist + value-check
Backend -> geo_provider.resolve(kind,value)
   alt phone
      provider -> phonenumbers : parse/region   (или calling-code fallback)
      provider -> region_centroids.json : centroid
   alt ip
      provider -> ipaddress : validate
      provider -> geoip2 Reader(GEOIP_DB_PATH) : city(ip)
   alt domain
      provider -> dnspython : resolve A
      provider -> geocode_ip -> geoip2
   provider -> capabilities.record() : mode
provider --> Backend : {status, lat, lng, country, ...}
Backend --> Клиент : {type, value, result} (HTTP 200)
```

### Состояния
- **Начальное:** запрос принят.
- **Промежуточные:** валидация → диспетч → резолв (возможны сетевые/DNS ожидания).
- **Конечное:** `result.status` ∈ {`ok`, `fallback`, `disabled`} либо обёртка-disabled роутера; всегда HTTP 200 (кроме 422 валидации).

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| 422 Unprocessable | Нет `type`/`value` в теле | FastAPI Pydantic-ошибка | Прислать оба поля |
| `disabled` "unsupported type" | type вне whitelist | HTTP 200, `geo_intel.py:35-39` | Использовать phone/ip/domain |
| `disabled` "empty value" | value пустой после strip | HTTP 200, `geo_intel.py:41` | Передать непустое значение |
| `result.status=disabled` "geoip2 not installed" | нет пакета `geoip2` | HTTP 200, graceful (`geo.py:242-243`) | Установить geoip2 |
| `result.status=disabled` "GEOIP_DB_PATH not set / not found" | нет env / нет файла `.mmdb` | HTTP 200 (`geo.py:247-251`) | Задать путь к GeoLite2 |
| `result.status=fallback` "address not found" | IP отсутствует в БД | HTTP 200 (`geo.py:265-276`) | — (норма) |
| `result.status=disabled` "dnspython not installed" | нет пакета dns | HTTP 200 (`geo.py:334-335`) | Установить dnspython |
| `result.status=fallback` "DNS resolution failed" | NXDOMAIN/таймаут | HTTP 200 (`geo.py:354-366`) | Проверить домен/сеть |
| `result.status=fallback` "could not determine region" | телефон без валидного CC | HTTP 200 (`geo.py:140-151`) | Дать номер в E.164 |
| `result.status=fallback` "no centroid for region X" | регион не в bundled JSON | HTTP 200 (`geo.py:155-166`) | Дополнить `region_centroids.json` |
| `not a valid IP` | строка не IP | `disabled` HTTP 200 (`geo.py:238-239`) | Прислать корректный IP |
| `{"status":"disabled","reason":"error: ..."}` | любое исключение провайдера | HTTP 200, перехват (`geo_intel.py:47-49`) | Анализ логов `amw.routers.geo_intel` |

### Права доступа
- Авторизации на endpoint нет (`geo_intel.py:29`) [ФАКТ]. В dev (`AUTH_ENABLED=false`) — анонимно/синтетический admin. В prod (`AUTH_ENABLED=true`) — лишь глобальные rate-limit/audit; ролевого ограничения нет [ФАКТ/ПРЕДПОЛОЖЕНИЕ]. Риск: открытый DNS-резолвер/гео-lookup может быть использован как SSRF/recon-вектор (домен резолвится сервером) [ПРЕДПОЛОЖЕНИЕ].

### Edge Cases
- **Пустые данные:** value="" → disabled; type="" → unsupported.
- **Некорректные данные:** мусорный IP/хост → disabled (валидация regex/ipaddress).
- **Потеря соединения:** DNS-таймаут (`GEO_DNS_TIMEOUT`) → fallback, не зависает дольше lifetime.
- **Дубликаты:** stateless — идемпотентно.
- **Конкурентные действия:** `_geoip_reader`/`_load_centroids` кешируются через `lru_cache` (`geo.py:89,309`); запись `record` под `threading.Lock` (`capabilities.py:50`) [ФАКТ].
- **Деградация capability:** телефон деградирует `phonenumbers`→calling-code-таблица (`geo.py:189-191`); IP/домен без зависимостей/БД → `disabled`, но без фабрикации координат (`geo.py:11-17`). `mode()` решает `real` vs `fallback` (`geo.py:73-83`).
- **NANP-неоднозначность:** для +1 регион выводится через `_CALLING_CODE_TO_REGION` → US, даже если фактически Канада/Карибы (`geo.py:204-207`) [ФАКТ].

### Пример
Запрос:
```json
POST /api/geo/resolve
{"type":"phone","value":"+7 701 234 56 78"}
```
`phonenumbers.parse` → регион `KZ` → `_centroid_for("KZ")` из JSON → `{lat:48.0196,lng:66.9237,name:"Kazakhstan"}`. Ответ:
```json
{"type":"phone","value":"+7 701 234 56 78",
 "result":{"status":"ok","lat":48.0196,"lng":66.9237,"country":"Kazakhstan",
           "country_code":"KZ","region":"Kazakhstan","kind":"phone","source":"phonenumbers"}}
```
Без `phonenumbers`: `_region_from_calling_code` по префиксу `7` → `RU` (longest-prefix даёт RU раньше, чем распознан казахстанский диапазон) — известное ограничение фолбэка (`geo.py:211-220`, `_CALLING_CODE_TO_REGION["7"]="RU"`) [ФАКТ].

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | POST `{type,value}` | Pydantic-валидация | 422 при нехватке полей |
| 2 | — | whitelist + value-check | disabled при нарушении |
| 3 | — | `geo_provider.resolve` диспетч | вызов нужного геокодера |
| 4 | — | phonenumbers/geoip2/dnspython + `record` | result dict |
| 5 | — | обёртка `{type,value,result}` | HTTP 200 |

---

## Функционал 3 — `GET /geo/capability` (проба режима провайдера)

### Общая информация
- **Название:** Проба возможностей гео-провайдера.
- **Назначение:** Сообщить, в каком режиме работает гео-провайдер: `real` или `fallback`.
- **Для кого (роль):** Оператор/админ (диагностика готовности окружения), UI для условного включения функций. Авторизации нет (`geo_intel.py:54`) [ФАКТ].
- **Где расположен:** Backend — `backend/app/routers/geo_intel.py:54-62`; логика режима — `geo.mode()` (`geo.py:73-83`). Во фронтенд-странице `geo/page.tsx` не вызывается [ФАКТ].

### Бизнес-логика
- Capability-gating: позволяет понять, активны ли реальные бэкенды (phonenumbers+центроиды или GeoIP DB), чтобы UI/оркестратор решали, показывать ли «реальные» функции или фолбэк.
- Используется при старте/мониторинге и в системной сводке возможностей (`capabilities.report()` агрегирует все провайдеры на `/api/system/capabilities`, `capabilities.py:58-69`) [ФАКТ — отдельный endpoint].

### Пошаговый сценарий
1. **Клиент** шлёт `GET /api/geo/capability`.
2. **Backend:** лениво импортирует провайдер, вызывает `geo_provider.mode()` (`geo_intel.py:57-60`).
3. **`mode()`:** возвращает `real`, если `has_module("phonenumbers")` и центроиды загружаются (`geo.py:79`), ИЛИ если задан `GEOIP_DB_PATH`, есть `geoip2` и файл существует (`geo.py:81-82`); иначе `fallback` (`geo.py:83`) [ФАКТ].
4. **Backend:** возвращает `{"status":"ok","mode":...}`; при исключении импорта — `{"status":"disabled","reason":...}` (`geo_intel.py:60-62`).

- **Сохраняемые данные:** нет.
- **Проверки:** наличие модулей/файла БД (через `has_module`, `os.path.isfile`).
- **Ограничения:** `mode()` не различает «phone-real, ip-disabled» — отдаёт единый агрегат [ФАКТ].

### Техническая реализация
- **API:** `GET /api/geo/capability`.
- **Тело запроса:** нет.
- **Ответ:** `{"status":"ok","mode":"real"|"fallback"}` или `{"status":"disabled","reason":<str>}`.
- **Валидации (Pydantic):** нет.
- **Бизнес-правила:** см. `mode()` выше.
- **Таблицы/модели БД:** нет.
- **Очереди:** нет.
- **События:** `mode()` сам по себе не вызывает `record()` (он только читает `has_module`/`env`), реестр заполняется при фактических резолвах [ФАКТ].
- **Интеграции:** косвенно проверяет наличие `phonenumbers`/`geoip2` и env `GEOIP_DB_PATH` (`capabilities.py:26-46`).

### Sequence Diagram
```
Клиент -> Backend(GET /api/geo/capability)
Backend -> geo_provider.mode()
mode -> has_module("phonenumbers") + _load_centroids()
mode -> env("GEOIP_DB_PATH") + has_module("geoip2") + os.path.isfile
mode --> Backend : "real" | "fallback"
Backend --> Клиент : {"status":"ok","mode":...}
```

### Состояния
- **Начальное:** запрос принят.
- **Промежуточные:** проверка модулей/файла.
- **Конечное:** `mode` определён; либо `disabled` при сбое импорта.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| `{"status":"disabled","reason":...}` | сбой импорта провайдера | HTTP 200 (`geo_intel.py:61-62`) | Починить зависимости/модуль |
| `mode="fallback"` | ни phonenumbers+центроиды, ни GeoIP DB | HTTP 200 (`geo.py:83`) | Установить phonenumbers или задать `GEOIP_DB_PATH` |
| Центроиды не читаются | нет/битый `region_centroids.json` | `_load_centroids()` → `{}`, лог warning (`geo.py:99-101`), `mode` может стать fallback | Восстановить JSON-файл |

### Права доступа
- Авторизации нет (`geo_intel.py:54`) [ФАКТ]. Диагностический endpoint; раскрывает наличие гео-БД/библиотек — мягкая утечка конфигурации [ПРЕДПОЛОЖЕНИЕ]. В prod рекомендуется ограничить admin.

### Edge Cases
- **Пустые данные:** н/п (нет ввода).
- **Некорректные данные:** н/п.
- **Потеря соединения:** н/п (локальные проверки).
- **Дубликаты/конкурентность:** идемпотентно; `_load_centroids` кешируется `lru_cache(maxsize=1)`.
- **Деградация capability:** именно этот endpoint и сообщает о деградации; всегда HTTP 200.

### Пример
Окружение: установлен `phonenumbers`, `region_centroids.json` валиден, `GEOIP_DB_PATH` не задан.
```json
GET /api/geo/capability  ->  {"status":"ok","mode":"real"}
```
Если ни phonenumbers, ни GeoIP не доступны → `{"status":"ok","mode":"fallback"}`.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | GET `/geo/capability` | импорт провайдера | — |
| 2 | — | `mode()`: проверки модулей/БД | `real`/`fallback` |
| 3 | — | сериализация | `{"status":"ok","mode":...}` |

---

## Сводные замечания по домену
- **Связь с таблицами:** `cases` используется только в `GET /geo` (`geo.py:17`); таблица `entities` в коде домена **не читается и не пишется** ни одним из трёх endpoint'ов [ФАКТ]. Привязка резолва к сущности отсутствует в этом срезе — `POST /geo/resolve` чисто вычислительный.
- **Отсутствие фронтенд-интеграции resolve/capability:** страница `geo/page.tsx` использует только `/geo`; для `POST /geo/resolve` и `GET /geo/capability` UI в указанном файле нет [ФАКТ] — это бэкенд-API без потребителя на странице гео-разведки.
- **Контракт надёжности:** `geo_intel.py` гарантирует «никогда не 500» (двойной перехват: явный try/except + graceful-dict провайдера) — `geo_intel.py:43-49`, `geo.py` (каждая функция «never raises», `geo.py:24,133,231,324`) [ФАКТ].
- **Безопасность (приоритетная находка):** все три endpoint'а без ролевой защиты; `POST /geo/resolve` инициирует серверный DNS-резолв произвольного домена — потенциальный recon/SSRF-вектор при публичном доступе [ПРЕДПОЛОЖЕНИЕ].

Релевантные файлы: `/var/www/ai-media-watch/backend/app/routers/geo.py`, `/var/www/ai-media-watch/backend/app/routers/geo_intel.py`, `/var/www/ai-media-watch/backend/app/providers/geo.py`, `/var/www/ai-media-watch/backend/app/data/region_centroids.json`, `/var/www/ai-media-watch/backend/app/capabilities.py`, `/var/www/ai-media-watch/backend/app/models.py`, `/var/www/ai-media-watch/frontend/app/geo/page.tsx`, `/var/www/ai-media-watch/frontend/lib/api.ts`, `/var/www/ai-media-watch/backend/app/main.py`.


---

## Домен: Списки наблюдения, алерты, мониторы сущностей

Домен охватывает три связанные подсистемы AI Media Watch:
1. **Списки наблюдения (watchlists)** — аналитик задаёт приоритетные термины/индикаторы; движок `app/alerting.py` сопоставляет с ними новые кейсы и порождает оповещения.
2. **Оповещения (alerts)** — центр уведомлений: лента на странице watchlists и колокольчик в шапке.
3. **Мониторы сущностей (entity_monitors)** — фиксация базового уровня связей сущности и показ дельты со временем (страница `/ops`).

Поддерживающие таблицы: `watchlists` ([ФАКТ] models.py:224-234), `alerts` ([ФАКТ] models.py:237-247), `alert_rules` ([ФАКТ] models_rules.py:20-32), `entity_monitors` ([ФАКТ] models_ops.py, `EntityMonitor`).

**Сквозной факт по правам доступа [ФАКТ]:** ни один endpoint в `watchlists.py` и `intel_ops.py` не объявляет `Depends(get_current_user)` или `require_role(...)` (в отличие от `gdpr.py:51,125`). При `AUTH_ENABLED=false` (значение по умолчанию — auth.py:279, security/__init__.py:24) действует синтетический admin (auth.py:33-40). Даже при `AUTH_ENABLED=true` маршрутного гейтинга на этих эндпоинтах нет — доступ ограничивается только глобальным middleware (ratelimit/audit, main.py:200-214), если он включён. Поэтому ниже в секции «Права доступа» для всех функционалов это повторяющееся [ПРЕДПОЛОЖЕНИЕ]: фактического разграничения ролей нет.

---

## Функционал 1 — GET /watchlists (список наблюдения)

### Общая информация
- **Название:** Получение активных списков наблюдения.
- **Назначение:** Вернуть все термины наблюдения, отсортированные по числу совпадений.
- **Для кого:** Аналитик (роль не проверяется — см. сквозной факт).
- **Где расположен:** Backend `backend/app/routers/watchlists.py:23-35` (`list_watchlists`); Frontend `frontend/app/watchlists/page.tsx:29` (хук `useApi("/watchlists")`).

### Бизнес-логика
Даёт аналитику обзор того, какие индикаторы система отслеживает и какие из них наиболее «горячие» (сортировка по `hits`). Поддерживает процесс настройки крим-разведки: аналитик видит, какие термины реально срабатывают на потоке видео. [ФАКТ] watchlists.py:25 — `order_by(Watchlist.hits.desc())`.

### Пошаговый сценарий
1. **Пользователь** открывает `/watchlists`.
   - Интерфейс: страница «Списки наблюдения и оповещения» (page.tsx:59).
   - Frontend: `useApi<{items: WatchlistItem[]}>("/watchlists")` (page.tsx:29) делает GET.
   - Backend: `list_watchlists` запрашивает все `Watchlist` (watchlists.py:25).
   - Сервисы: только БД через `get_db`.
   - Передаётся: нет тела.
   - Сохраняется: ничего (read-only).
   - Проверки/ограничения: нет фильтров, нет пагинации, нет лимита — возвращаются ВСЕ строки.
2. Frontend рендерит карточку «Активные списки наблюдения» (page.tsx:105-138); пока `loading` — 5 скелетонов (page.tsx:113).

### Техническая реализация
- **API:** `GET /api/watchlists` (префикс `/api` из main.py:244).
- **Тело запроса:** отсутствует.
- **Структура ответа:** `{"items":[{id, term, type, severity, note, hits, enabled, created_at(ISO)}]}` (watchlists.py:26-35).
- **Валидации:** нет (нет query-параметров).
- **Бизнес-правила:** сортировка по `hits` desc.
- **Таблицы/модели:** `watchlists` (models.py:224).
- **Очереди/события/интеграции:** нет.

### Sequence Diagram
Пользователь -> Страница /watchlists -> useApi(GET /api/watchlists) -> FastAPI list_watchlists -> Session.query(Watchlist).order_by(hits desc) -> Postgres -> JSON {items[]} -> рендер списка.

### Состояния
- Начальное: `loading=true`, данных нет.
- Промежуточное: запрос в полёте.
- Конечное: список заполнен либо пуст (карточка без строк); при ошибке — `ErrorState` (page.tsx:69).

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| Сетевая/5xx | БД недоступна, исключение в SQLAlchemy | `useApi` выставляет `error`, рендерится `ErrorState` (page.tsx:69) | Проверить БД/бэкенд; повтор `reload()` |
| Пустой ответ | Нет записей | `items=[]`, карточка пустая (визуально пусто) | Добавить термины |

### Права доступа
[ПРЕДПОЛОЖЕНИЕ] Любой вызывающий; в dev-режиме синтетический admin. Разграничения нет.

### Edge Cases
- Пустые данные: `items: []`.
- Большой объём: лимита нет — потенциальная деградация при тысячах терминов [ПРЕДПОЛОЖЕНИЕ].
- Потеря соединения: `ErrorState`.
- Дубликаты: возможны термины с разными slug (см. POST).
- Capability-gating: не зависит от внешних ключей.

### Пример
В БД 3 термина: `guaranteed (hits=12)`, `aviator (hits=5)`, `casino (hits=0)`. Ответ упорядочит их 12→5→0; UI покажет «guaranteed · Ключевое слово · 12 совпадений».

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Открыл /watchlists | GET /api/watchlists, query desc по hits | Список терминов |
| 2 | — | Рендер карточки | Видны термины/счётчики |

---

## Функционал 2 — POST /watchlists (создать термин)

### Общая информация
- **Название:** Добавление термина в список наблюдения.
- **Назначение:** Создать новую запись `Watchlist` с детерминированным slug-идентификатором.
- **Для кого:** Аналитик.
- **Где расположен:** Backend `watchlists.py:38-51` (`create_watchlist`); Frontend `page.tsx:37-42` (`add()`), форма page.tsx:80-101.

### Бизнес-логика
Позволяет аналитику расширять покрытие крим-разведки (новые ключевые слова, кошельки, домены, телеграм-хендлы, категории). Срабатывания по этим терминам затем формируют алерты при обработке кейсов через `alerting.evaluate`. [ФАКТ] alerting.py:33 фильтрует именно `Watchlist.enabled`.

### Пошаговый сценарий
1. **Пользователь** вводит термин, выбирает тип (keyword/wallet/telegram/domain/category — page.tsx:88-94) и severity (critical/high/medium — page.tsx:95-99), нажимает «Добавить» или Enter (page.tsx:85).
2. Frontend: `add()` проверяет `term.trim()` (page.tsx:38), вызывает `apiPost("/watchlists", {term, type, severity})` (page.tsx:39). **Поле `note` с фронта не передаётся** [ФАКТ] page.tsx:39.
3. Backend: проверка `body.term.strip()` иначе 400 (watchlists.py:40-41).
4. Backend генерирует slug: `"wl_" + re.sub(r"[^a-z0-9]+","_", term.lower())[:24]` (watchlists.py:42).
5. Цикл устранения коллизий: пока `db.get(Watchlist, slug)` существует — добавляет суффикс `_1`, `_2`... (watchlists.py:43-46).
6. Создаёт `Watchlist(id=slug, term=term.strip(), type, severity, note)` и commit (watchlists.py:47-50). `hits=0`, `enabled=True` (default, models.py:232-233).
7. Frontend: `setTerm("")`, `reload()` (page.tsx:40-41).

### Техническая реализация
- **API:** `POST /api/watchlists`.
- **Тело запроса (Pydantic `WatchlistBody`, watchlists.py:16-20):** `{term:str, type:str="keyword", severity:str="high", note:str=""}`.
- **Структура ответа:** `{id, term, type, severity}` (watchlists.py:51) — **без `note`, `hits`, `enabled`, `created_at`**.
- **Валидации:** Pydantic типизирует поля; явная бизнес-проверка непустого term (watchlists.py:40).
- **Бизнес-правила:** уникальность через slug-коллизию; severity/type **не enum-валидируются** — допускается любая строка [ФАКТ] (нет `Literal`/валидатора).
- **Таблицы:** `watchlists`.
- **Очереди/события:** ActivityEvent НЕ пишется (в отличие от импорта intel_ops.py:381). [ФАКТ]
- **Интеграции:** нет.

### Sequence Diagram
Пользователь -> форма «Добавить термин» -> add() -> apiPost(POST /api/watchlists) -> create_watchlist -> проверка term -> генерация slug -> цикл коллизий (db.get) -> db.add+commit -> JSON {id,...} -> reload() -> обновлённый список.

### Состояния
- Начальное: поля формы пустые/дефолтные.
- Промежуточное: запрос идёт (UI не блокирует кнопку — нет busy-флага [ФАКТ]).
- Конечное: термин в БД, поле term очищено, список перезагружен.

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| `term required` | Пустой/пробельный term | HTTPException | 400 | Ввести непустой термин |
| Дубликат термина | Совпадение slug | Создаётся новая запись с суффиксом `_1` (НЕ дедуп) | 200 | Удалить лишнее вручную |
| Невалидный type/severity | Любая строка проходит | Сохраняется как есть; matcher по неизвестному type попадёт в ветку keyword (alerting.py:40) | 200 | Согласовать значения с UI |
| 500 | Ошибка БД при commit | Необработанное исключение, нет rollback | 500 | Повтор |

### Права доступа
[ПРЕДПОЛОЖЕНИЕ] Не разграничено; dev — синтетический admin.

### Edge Cases
- Термин из не-латиницы/спецсимволов: `re.sub` вырежет всё → slug может стать `"wl_"` (пустой хвост), коллизии разрешатся суффиксами. [ФАКТ] watchlists.py:42 — кириллица не попадает в `[a-z0-9]`.
- Очень длинный term: slug усекается до 24 символов хвоста.
- Конкурентное создание одинакового slug: возможна гонка между `db.get` и `commit` (нет уникального индекса сверх PK) → при PK-конфликте IntegrityError → 500 [ПРЕДПОЛОЖЕНИЕ].
- note: всегда пустой при создании через UI (UI его не шлёт).

### Пример
Аналитик вводит `term="aviator predictor"`, type=keyword, severity=high. slug = `wl_aviator_predictor`. Ответ `{"id":"wl_aviator_predictor","term":"aviator predictor","type":"keyword","severity":"high"}`. Повторный ввод того же → `wl_aviator_predictor_1`.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Ввёл термин+тип+severity | Валидация term | Готов к отправке |
| 2 | Нажал «Добавить» | POST, slug, dedup-suffix, commit | Запись создана |
| 3 | — | reload() | Термин в списке |

---

## Функционал 3 — POST /watchlists/{id}/toggle (вкл/выкл термин)

### Общая информация
- **Название:** Переключение активности термина.
- **Назначение:** Инвертировать `enabled` у `Watchlist`.
- **Для кого:** Аналитик.
- **Где расположен:** Backend `watchlists.py:54-61`; Frontend `page.tsx:43-46` (`toggle`), кнопка Power (page.tsx:129-131).

### Бизнес-логика
Временно отключить термин без удаления (сохранив `hits`/историю). Отключённые термины исключаются движком (alerting.py:33 фильтрует `enabled.is_(True)`), поэтому новые алерты по ним не порождаются. [ФАКТ]

### Пошаговый сценарий
1. Пользователь жмёт иконку Power у строки (page.tsx:129).
2. Frontend: `apiPost("/watchlists/${id}/toggle", {})` → `reload()` (page.tsx:44-45).
3. Backend: `db.get(Watchlist, wl_id)`; если None → 404 (watchlists.py:56-58).
4. `wl.enabled = not wl.enabled`; commit (watchlists.py:59-60).
5. UI: выключенная строка получает `opacity-50` (page.tsx:120).

### Техническая реализация
- **API:** `POST /api/watchlists/{wl_id}/toggle`, тело пустое `{}`.
- **Ответ:** `{id, enabled}` (watchlists.py:61).
- **Валидации:** существование записи.
- **Таблицы:** `watchlists`.
- **События:** ActivityEvent не пишется. [ФАКТ]

### Sequence Diagram
Пользователь -> кнопка Power -> toggle() -> POST /toggle -> db.get -> инверсия enabled -> commit -> {id,enabled} -> reload() -> строка тускнеет/восстанавливается.

### Состояния
- Начальное: enabled=true (или текущее).
- Конечное: инвертировано.

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| `Watchlist not found` | Нет записи с id | HTTPException | 404 | Обновить список |
| 500 | Ошибка commit | Необработанное | 500 | Повтор |

### Права доступа
[ПРЕДПОЛОЖЕНИЕ] Не разграничено.

### Edge Cases
- Двойной быстрый клик (конкурентность): два toggle подряд вернут исходное состояние; нет блокировки/optimistic UI — возможна рассинхронизация до `reload()` [ПРЕДПОЛОЖЕНИЕ].
- Запись удалена параллельно → 404, UI всё равно делает `reload()` (page.tsx:45), строка исчезнет.

### Пример
Термин `wl_casino` enabled=true → клик → ответ `{"id":"wl_casino","enabled":false}`, строка тускнеет, движок перестаёт по нему алертить.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Клик Power | db.get + инверсия | enabled изменён |
| 2 | — | reload | Визуальное обновление |

---

## Функционал 4 — DELETE /watchlists/{id}

### Общая информация
- **Название:** Удаление термина наблюдения.
- **Назначение:** Полностью удалить запись `Watchlist`.
- **Для кого:** Аналитик.
- **Где расположен:** Backend `watchlists.py:64-71`; Frontend `page.tsx:47-50` (`remove`), кнопка Trash2 (page.tsx:132-134).

### Бизнес-логика
Очистка списка от неактуальных терминов. Внимание: связанные `Alert.watchlist_id` ссылаются на удаляемую запись (models.py:242, FK без cascade) — после удаления алерты остаются с «висящим» watchlist_id. [ПРЕДПОЛОЖЕНИЕ] возможна нарушенная ссылочная целостность, если FK enforced (зависит от драйвера/настроек).

### Пошаговый сценарий
1. Пользователь жмёт Trash2 (page.tsx:132).
2. Frontend: `apiDelete("/watchlists/${id}")` → `reload()`.
3. Backend: `db.get`; None → 404 (watchlists.py:67-68); иначе `db.delete`+commit (69-70).

### Техническая реализация
- **API:** `DELETE /api/watchlists/{wl_id}`.
- **Ответ:** `{"deleted": wl_id}` (watchlists.py:71).
- **Таблицы:** `watchlists`.
- **События:** нет ActivityEvent. [ФАКТ]
- **Подтверждения в UI:** нет confirm-диалога — удаление по одному клику. [ФАКТ] page.tsx:132.

### Sequence Diagram
Пользователь -> Trash2 -> remove() -> DELETE -> db.get -> db.delete -> commit -> {deleted} -> reload() -> строка исчезает.

### Состояния: существует → удалена.

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| `Watchlist not found` | Нет записи | HTTPException | 404 | Обновить |
| IntegrityError | FK от alerts (если enforced) | 500 | 500 | Удалить связанные алерты/смягчить FK |

### Права доступа
[ПРЕДПОЛОЖЕНИЕ] Не разграничено — опасно: удаление без роли/подтверждения.

### Edge Cases
- Удаление термина с историей `hits` — счётчик теряется безвозвратно.
- Существующие алерты с этим watchlist_id осиротеют.
- Двойной DELETE: второй вернёт 404.

### Пример
Клик по `wl_casino` → `{"deleted":"wl_casino"}`, строка пропадает после reload.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Клик Trash | db.get+delete+commit | Запись удалена |
| 2 | — | reload | Список обновлён |

---

## Функционал 5 — GET /alerts (лента оповещений + колокольчик)

### Общая информация
- **Название:** Получение ленты оповещений.
- **Назначение:** Вернуть последние алерты + счётчики непрочитанных/всего.
- **Для кого:** Аналитик.
- **Где расположен:** Backend `watchlists.py:74-91`; Frontend `page.tsx:30-32` (лента, `/alerts?limit=40`) и `components/notifications.tsx:13` (колокольчик, `/alerts?limit=12`).

### Бизнес-логика
Центр уведомлений: показывает срабатывания списков наблюдения (`alerting.evaluate`) и правил (`rules.evaluate_rules`, rules.py:161). Колокольчик опрашивает сервер каждые 12 сек (notifications.tsx:19) — «живые» оповещения без перезагрузки. Источник алертов: движок alerting.py:66 и движок правил rules.py:161. [ФАКТ]

### Пошаговый сценарий
1. На странице/в шапке Frontend GET `/alerts?limit=N` (опц. `unread_only`).
2. Backend: `q=query(Alert)`; если `unread_only` — фильтр `is_read=False` (watchlists.py:77-78); сортировка `created_at desc`, `limit` (79).
3. Возвращает `items` + агрегаты `unread` (count is_read=False) и `total` (count) — **отдельными запросами** (watchlists.py:89-90).
4. UI: непрочитанные подсвечиваются (page.tsx:161, notifications.tsx:77); бейдж `unread` (page.tsx:62-66, notifications.tsx:45-49 «9+» при >9).

### Техническая реализация
- **API:** `GET /api/alerts?unread_only=bool&limit=int` (дефолты `unread_only=false`, `limit=50`, watchlists.py:75).
- **Ответ:** `{items:[{id, case_id, watchlist_id, title, detail, severity, is_read, created_at}], unread:int, total:int}` (watchlists.py:80-91).
- **Валидации:** query-параметры типизированы FastAPI; верхней границы `limit` нет [ФАКТ].
- **Таблицы:** `alerts` (models.py:237).
- **События/интеграции:** read-only.
- **Поллинг:** клиентский `setInterval(reload,12000)` (notifications.tsx:18-21).

### Sequence Diagram
Пользователь/таймер -> useApi(GET /api/alerts?limit) -> list_alerts -> query(Alert) [+filter unread] order desc limit -> + count(unread) + count(total) -> Postgres -> JSON -> рендер ленты/бейджа.

### Состояния
- Начальное: данных нет.
- Промежуточное: периодический реполл (колокольчик).
- Конечное: лента + счётчики; пустая лента → «Оповещений нет»/«No alerts» (page.tsx:184, notifications.tsx:88).

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| Сетевая | бэкенд недоступен | На странице `ErrorState`; в колокольчике — `data` undefined, «No alerts» | — | Восстановить связь |
| Большой limit | Клиент задаёт огромный limit | Возвращаются все (нет cap) — нагрузка | 200 | Ввести max-limit на бэкенде |

### Права доступа
[ПРЕДПОЛОЖЕНИЕ] Не разграничено.

### Edge Cases
- Пусто: `items:[]`, `unread:0`.
- `watchlist_id`=null (алерт от правила, rules.py:161 не задаёт watchlist_id) — поле null, UI это не использует.
- `case_id`=null — ссылка на кейс не рендерится; колокольчик ведёт на `/watchlists` (notifications.tsx:72).
- Поллинг при потере связи: тихо игнорируется, бейдж замирает на последнем значении.
- Производительность: 3 запроса на вызов (items+2 count) ×каждые 12 сек ×каждый клиент [ПРЕДПОЛОЖЕНИЕ нагрузки].

### Пример
2 алерта, 1 непрочитан. GET `/alerts?limit=40` → `{items:[{id:2,title:"Срабатывание списка наблюдения: aviator",is_read:false,...},{id:1,...is_read:true}], unread:1, total:2}`. Бейдж «1 непрочитанных».

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Открыл страницу/тик таймера | GET /alerts, query+2 count | items+unread+total |
| 2 | — | Рендер | Лента/бейдж |

---

## Функционал 6 — POST /alerts/{id}/read (отметить одно прочитанным)

### Общая информация
- **Название:** Пометка оповещения прочитанным.
- **Назначение:** Установить `is_read=True` у конкретного `Alert`.
- **Для кого:** Аналитик.
- **Где расположен:** Backend `watchlists.py:94-101`. **Frontend: прямого вызова нет.** [ФАКТ] — ни `page.tsx`, ни `notifications.tsx` не вызывают `/alerts/{id}/read`; в колокольчике клик по алерту лишь переходит по ссылке (notifications.tsx:70-73), не помечая прочитанным.

### Бизнес-логика
API для индивидуального dismiss оповещения. Существует для полноты, но в текущем UI не задействован — отметка идёт только через «read-all».

### Пошаговый сценарий (API)
1. Вызов `POST /api/alerts/{alert_id}/read`.
2. Backend: `db.get(Alert, alert_id)`; None → 404 (watchlists.py:97-98); иначе `is_read=True`+commit.

### Техническая реализация
- **API:** `POST /api/alerts/{alert_id}/read` (alert_id:int), тело пустое.
- **Ответ:** `{id, is_read:true}` (watchlists.py:101).
- **Валидации:** существование; alert_id типизирован int (нечисловой → 422).
- **Таблицы:** `alerts`.

### Sequence Diagram
Клиент -> POST /alerts/{id}/read -> db.get(Alert) -> is_read=True -> commit -> {id,is_read:true}.

### Состояния: is_read false → true.

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| `Alert not found` | Нет id | HTTPException | 404 | Проверить id |
| 422 | Нечисловой alert_id | Валидация пути | 422 | Передать int |

### Права доступа
[ПРЕДПОЛОЖЕНИЕ] Не разграничено.

### Edge Cases
- Повторная отметка уже прочитанного: идемпотентно (снова true).
- Не используется фронтом — «мёртвый» с точки зрения UX путь [ПРЕДПОЛОЖЕНИЕ].

### Пример
`POST /alerts/2/read` → `{"id":2,"is_read":true}`; счётчик unread при следующем GET уменьшится на 1.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Вызов API | db.get+is_read=True+commit | Алерт прочитан |

---

## Функционал 7 — POST /alerts/read-all (отметить все прочитанными)

### Общая информация
- **Название:** Массовая пометка прочитанным.
- **Назначение:** Установить `is_read=True` всем непрочитанным.
- **Для кого:** Аналитик.
- **Где расположен:** Backend `watchlists.py:104-108`; Frontend `page.tsx:51-54` (`readAll`, кнопка page.tsx:147) и `notifications.tsx:33-36` («Read all»).

### Бизнес-логика
Быстрая очистка центра уведомлений после разбора. Используется обоими интерфейсами.

### Пошаговый сценарий
1. Пользователь жмёт «Отметить все прочитанными» (page.tsx:147) или «Read all» (notifications.tsx:64).
2. Frontend: `apiPost("/alerts/read-all", {})` → `reloadAlerts()/reload()`.
3. Backend: bulk-update `query(Alert).filter(is_read=False).update({is_read:True})`; commit; возвращает число (watchlists.py:106-108).

### Техническая реализация
- **API:** `POST /api/alerts/read-all`, тело пустое.
- **Ответ:** `{"marked": n}` (watchlists.py:108).
- **Бизнес-правило:** массовый UPDATE одним запросом (эффективно).
- **Таблицы:** `alerts`.

### Sequence Diagram
Пользователь -> «Read all» -> readAll() -> POST /alerts/read-all -> bulk UPDATE is_read=True WHERE is_read=False -> commit -> {marked:n} -> reload -> бейдж обнуляется.

### Состояния: набор непрочитанных → все прочитаны (unread=0).

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| 500 | Ошибка БД | Необработанное | 500 | Повтор |
| Нет непрочитанных | unread=0 | `{marked:0}` | 200 | — |

### Права доступа
[ПРЕДПОЛОЖЕНИЕ] Не разграничено.

### Edge Cases
- Конкурентность: новый алерт, пришедший после UPDATE но до reload, останется непрочитанным — корректно.
- Пустая таблица: `marked:0`.

### Пример
5 непрочитанных → `POST /alerts/read-all` → `{"marked":5}`, бейдж исчезает.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Клик «Read all» | bulk UPDATE+commit | marked=N |
| 2 | — | reload | unread=0 |

---

## Функционал 8 — POST /monitors (поставить сущность на мониторинг)

### Общая информация
- **Название:** Создание монитора сущности.
- **Назначение:** Зафиксировать базовую линию (число связанных кейсов + средний риск) для отслеживания изменений.
- **Для кого:** Аналитик.
- **Где расположен:** Backend `intel_ops.py:406-445` (`create_monitor`); Frontend `frontend/app/entities/[id]/page.tsx:117-128` (кнопка «Следить за сущностью», строка 167).

### Бизнес-логика
Аналитик «подписывается» на сущность (кошелёк/телеграм/домен и т.д.); система запоминает baseline и затем в `GET /monitors` показывает прирост числа кейсов (`delta`) — индикатор того, что сущность снова «всплыла». baseline = `_entity_metrics` (intel_ops.py:56-66: число case_ids из `case_entities` и средний `risk_score` кейсов). [ФАКТ]

### Пошаговый сценарий
1. На странице сущности пользователь жмёт «Следить за сущностью» (entities/[id]/page.tsx:167).
2. Frontend `follow()`: guard от повтора (`followBusy/following`, page.tsx:118), `apiPost("/monitors", {entity_id:id})`; при `status==="created"` ставит `following=true` (page.tsx:121-122); ошибки тихо игнорируются (123-124).
3. Backend `create_monitor`:
   - `_ensure_tables()` — лениво создаёт таблицу `entity_monitors` (`checkfirst=True`, intel_ops.py:40-48). [ФАКТ] идемпотентно.
   - `db.get(Entity, entity_id)`; None → `{"status":"not_found"}` (HTTP 200!) (intel_ops.py:413-414).
   - `_entity_metrics` → (cases, risk).
   - Создаёт `EntityMonitor(entity_id, baseline_cases, baseline_risk, active=True, last_checked=now)`.
   - Пишет `ActivityEvent(kind="system", actor="intel-ops", ...)` (intel_ops.py:425-433). [ФАКТ — единственный аудит в домене на запись монитора].
   - commit; возвращает `{status:"created", id, entity_id, baseline_cases, baseline_risk}`.
   - Любое исключение → rollback + `{status:"error"}` (HTTP 200) (intel_ops.py:442-445).

### Техническая реализация
- **API:** `POST /api/monitors`.
- **Тело (Pydantic `MonitorBody`, intel_ops.py:402-403):** `{entity_id:str}`.
- **Ответ:** `{status, id, entity_id, baseline_cases, baseline_risk}` либо `{status:"not_found"/"error", error}`.
- **Бизнес-правила:** нет проверки на дубликат — одна сущность может иметь несколько активных мониторов [ФАКТ — нет уникального ограничения].
- **Таблицы:** `entity_monitors` (models_ops.py), читает `entities`, `case_entities`, `cases`.
- **Очереди:** нет Celery.
- **События:** ActivityEvent (system).
- **Интеграции:** нет внешних; networkx не задействован здесь.
- **Capability-gating:** таблица создаётся on-demand; при сбое создания — лог warning (intel_ops.py:47-48), затем операция падает в `{status:"error"}`.

### Sequence Diagram
Пользователь -> «Следить за сущностью» -> follow() -> POST /monitors {entity_id} -> _ensure_tables -> db.get(Entity) -> _entity_metrics(case_entities→cases) -> EntityMonitor.add + ActivityEvent.add -> commit -> {status:created,...} -> following=true.

### Состояния
- Начальное: `following=false`, монитора нет.
- Промежуточное: `followBusy=true`.
- Конечное: монитор создан (`active=True`), кнопка → «следим» (если created).

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| Сущность не найдена | нет Entity | `{status:"not_found"}` | 200 | Проверить entity_id |
| Ошибка БД/таблицы | сбой commit/create | rollback, `{status:"error",error}` | 200 | Проверить логи `amw.intel_ops` |
| 422 | нет поля entity_id | Pydantic | 422 | Передать entity_id |

### Права доступа
[ПРЕДПОЛОЖЕНИЕ] Не разграничено.

### Edge Cases
- Сущность без кейсов: baseline_cases=0, baseline_risk=0.0 (_entity_metrics intel_ops.py:59-60).
- Повторное «Следить»: создаст второй монитор-дубликат (нет dedup); UI ставит following=true и больше не шлёт, но через другую сессию дубликат возможен. [ФАКТ]
- Graceful-by-design: все ошибки → HTTP 200 с JSON (intel_ops.py:6 — политика модуля).
- Потеря соединения: фронт молча игнорирует (catch{}), кнопка остаётся доступной для повтора.

### Пример
Сущность `ent_wallet_abc` связана с 3 кейсами (риски 80,90,70). POST `/monitors {entity_id:"ent_wallet_abc"}` → `{"status":"created","id":7,"entity_id":"ent_wallet_abc","baseline_cases":3,"baseline_risk":80.0}`. ActivityEvent: «Поставлена на мониторинг сущность wallet: 0xabc...».

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Клик «Следить» | ensure_tables, get Entity, метрики | baseline вычислен |
| 2 | — | add monitor+event, commit | Монитор создан |
| 3 | — | following=true | Кнопка зафиксирована |

---

## Функционал 9 — GET /monitors (список мониторов с дельтой)

### Общая информация
- **Название:** Список активных мониторов сущностей.
- **Назначение:** Показать baseline vs текущее число кейсов/риск и дельту; обновить `last_checked`.
- **Для кого:** Аналитик.
- **Где расположен:** Backend `intel_ops.py:448-491`; Frontend `frontend/app/ops/page.tsx:210-319` (`MonitorsCard`, хук строка 211).

### Бизнес-логика
Дашборд наблюдения: какие сущности «зашевелились». `delta = current_cases - baseline_cases`; `changed = delta>0`. Сортировка ставит изменившиеся вверх (intel_ops.py:486). Каждый просмотр пересчитывает текущие метрики «на лету» — нет фоновой задачи. [ФАКТ — нет Celery, расчёт в request-handler].

### Пошаговый сценарий
1. Открытие `/ops` → `MonitorsCard` GET `/monitors`.
2. Backend: `_ensure_tables`; выбирает `EntityMonitor.active==True` desc by created_at (intel_ops.py:454-459).
3. Загружает карту всех `Entity` (intel_ops.py:460).
4. Для каждого монитора: `_entity_metrics` (текущие), `delta`, обновляет `m.last_checked=now` (intel_ops.py:464-468).
5. **commit** (записывает обновлённые last_checked — GET с побочным эффектом записи!) (intel_ops.py:485). [ФАКТ]
6. Сортировка `(changed, delta_cases) desc`; возврат `{items, count}`.
7. UI: таблица со значением/типом/baseline/дельтой(красная при >0)/риском(RiskPill)/бейдж «Есть новые» либо «Без изменений» (page.tsx:259-311).

### Техническая реализация
- **API:** `GET /api/monitors`.
- **Ответ:** `{items:[{id, entity_id, entity_type, entity_value, baseline_cases, baseline_risk, current_cases, current_risk, delta_cases, changed, created_at, last_checked}], count}`; при ошибке `{items:[], count:0, error}` (HTTP 200).
- **Бизнес-правила:** только active; пересчёт текущих метрик каждый раз.
- **Таблицы:** `entity_monitors`, `entities`, `case_entities`, `cases`.
- **Побочный эффект:** UPDATE last_checked + commit на GET.
- **Интеграции:** нет.

### Sequence Diagram
Пользователь -> /ops MonitorsCard -> GET /monitors -> ensure_tables -> query active monitors -> map Entity -> per monitor _entity_metrics + last_checked=now -> commit -> sort -> {items} -> таблица.

### Состояния
- Начальное: `loading` (Skeleton, page.tsx:235).
- Конечное: таблица; пусто → EmptyState с подсказкой про кнопку «Следить за сущностью» (page.tsx:239-244); ошибка → ErrorState (page.tsx:237).

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| Сбой запроса | БД/таблица | rollback, `{items:[],error}` → фронт `error` | 200 | Логи `amw.intel_ops`; ErrorState |
| Сущность удалена | нет Entity для monitor | `entity_type=""`, `entity_value=m.entity_id` (intel_ops.py:473-474) | 200 | Удалить монитор |

### Права доступа
[ПРЕДПОЛОЖЕНИЕ] Не разграничено.

### Edge Cases
- Нет мониторов: `items:[]`, EmptyState.
- Сущность без кейсов и осиротевшая: значение = entity_id.
- Параллельные GET: множественные commit last_checked — безопасно, но создаёт write-нагрузку на каждый просмотр [ПРЕДПОЛОЖЕНИЕ].
- delta может быть отрицательной (кейсы пропали) — UI красит красным только при >0, иначе серым (page.tsx:277-281).

### Пример
Монитор baseline=3; сейчас связано 5 кейсов → `delta_cases:2, changed:true`. Строка: значение (ссылка на /entities/...), тип, baseline 3, «+2» красным, RiskPill, бейдж «Есть новые».

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Открыл /ops | query active, пересчёт метрик | items с дельтой |
| 2 | — | last_checked=now, commit | Отметка проверки |
| 3 | — | сортировка changed/delta | Изменившиеся сверху |

---

## Функционал 10 — DELETE /monitors/{id} (снять с мониторинга)

### Общая информация
- **Название:** Удаление монитора сущности.
- **Назначение:** Прекратить наблюдение (физическое удаление строки).
- **Для кого:** Аналитик.
- **Где расположен:** Backend `intel_ops.py:494-509`; Frontend `frontend/app/ops/page.tsx:214-222` (`remove`, кнопка Trash2 строка 299-308).

### Бизнес-логика
Аналитик убирает сущность из наблюдения. Удаление физическое (`db.delete`), а не `active=False` — несмотря на наличие поля `active` (models_ops). [ФАКТ] intel_ops.py:503.

### Пошаговый сценарий
1. Пользователь жмёт Trash2 в строке монитора; `removing=id` блокирует кнопку (page.tsx:214-216, 302).
2. Frontend: `apiDelete("/monitors/${id}")` → `reload()` (page.tsx:217-218).
3. Backend: `_ensure_tables`; `db.get(EntityMonitor, monitor_id)`; None → `{status:"not_found", deleted:None}` (200); иначе `db.delete`+commit → `{status:"deleted", deleted:id}`.

### Техническая реализация
- **API:** `DELETE /api/monitors/{monitor_id}` (int).
- **Ответ:** `{status:"deleted", deleted:id}` / `{status:"not_found"}` / `{status:"error", error}` — все HTTP 200.
- **Таблицы:** `entity_monitors`.
- **События:** ActivityEvent НЕ пишется при удалении (в отличие от создания). [ФАКТ]

### Sequence Diagram
Пользователь -> Trash2 -> remove() -> DELETE /monitors/{id} -> ensure_tables -> db.get -> db.delete -> commit -> {status:deleted} -> reload -> строка исчезает.

### Состояния: монитор существует → удалён.

### Ошибки
| Ошибка | Причина | Реакция | HTTP | Исправление |
|---|---|---|---|---|
| not_found | нет id | `{status:"not_found",deleted:null}` | 200 | Обновить список |
| error | сбой commit | rollback, `{status:"error"}` | 200 | Логи |
| 422 | нечисловой id | Pydantic path | 422 | Передать int |

### Права доступа
[ПРЕДПОЛОЖЕНИЕ] Не разграничено.

### Edge Cases
- Двойное удаление: второй вызов → not_found (200), UI всё равно reload.
- Удаление во время чужого GET /monitors: безопасно (разные транзакции).
- `finally setRemoving(null)` всегда снимает блокировку (page.tsx:219-221).

### Пример
Клик по монитору id=7 → `{"status":"deleted","deleted":7}`, строка пропадает.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Клик Trash | get+delete+commit | Монитор удалён |
| 2 | — | reload | Таблица обновлена |

---

## Связанные служебные/фоновые механизмы домена (контекст)

Не входят в перечень обязательных endpoint-ов, но критичны для понимания того, как алерты и hits появляются:

- **`alerting.match_watchlists` / `alerting.evaluate` [ФАКТ] alerting.py:27-78** — служебная функция: при создании кейса (с `risk_score >= min_risk=78.0`) сопоставляет транскрипт/сущности/категорию с активными watchlists, инкрементирует `wl.hits += 1` (alerting.py:65) и создаёт `Alert` (66-77). Это единственный путь автоматического роста `hits` и появления алертов «срабатывание списка». Сервисная функция, вызывается из seed-генератора и ingestion-воркера (docstring alerting.py:3-5). [ПРЕДПОЛОЖЕНИЕ] вызывается в пайплайне ingest, не в роутерах watchlists.
  - Edge/capability: matcher для type∉{category,wallet,telegram,domain} падает в ветку keyword (alerting.py:40) — поэтому невалидный type из POST /watchlists всё равно работает как keyword.

- **`alert_rules` через `rules.evaluate_rules` [ФАКТ] rules.py:152-210** — второй источник алертов: правило при совпадении категории/min_risk/индикатора с действием `alert` создаёт `Alert` без `watchlist_id` (rules.py:161-171), пишет ActivityEvent (rules.py) и инкрементирует `rule.hits` (rules.py:198). Действия `escalate`/`notify` алертов в БД не создают. Таблица `alert_rules` принадлежит этому домену (models_rules.py:20-32), но её CRUD-эндпоинты (`GET/POST /rules`, `/rules/{id}/toggle`, `DELETE /rules/{id}`, `/rules/evaluate`) находятся в `rules.py`, а не в перечне аудита.

- **`POST /watchlists/import` [ФАКТ] intel_ops.py:328-396** — относится к доменным watchlists, хотя не в обязательном списке: массовый импорт CSV (term,type,severity). Дедуп по совпадению term (lower) при существующем slug (intel_ops.py:357-367), иначе суффиксы. Пишет ActivityEvent при created>0 (intel_ops.py:381-389). Все ошибки graceful → JSON с `error` (HTTP 200). Frontend: `frontend/app/ops/page.tsx:120-205` (`WatchlistImportCard`).

---

## Сводная таблица домена (capability-gating и аудит)

| Endpoint | Файл:строки | Аудит ActivityEvent | Graceful (HTTP 200 на ошибку) | Ключ/модуль (capability) |
|---|---|---|---|---|
| GET /watchlists | watchlists.py:23 | нет | нет (raise) | — |
| POST /watchlists | watchlists.py:38 | нет | нет (400/raise) | — |
| POST /watchlists/{id}/toggle | watchlists.py:54 | нет | нет (404) | — |
| DELETE /watchlists/{id} | watchlists.py:64 | нет | нет (404) | — |
| GET /alerts | watchlists.py:74 | нет | нет | — |
| POST /alerts/{id}/read | watchlists.py:94 | нет | нет (404) | не вызывается фронтом |
| POST /alerts/read-all | watchlists.py:104 | нет | нет | — |
| POST /monitors | intel_ops.py:406 | да (создание) | да | ленивое создание таблицы |
| GET /monitors | intel_ops.py:448 | нет (но commit last_checked) | да | — |
| DELETE /monitors/{id} | intel_ops.py:494 | нет | да | — |

**Ключевые наблюдения аудита [ФАКТ]:** (1) ни один CRUD watchlist/alert не пишет ActivityEvent — действия аналитика над списками наблюдения не аудируются; (2) `GET /monitors` имеет побочную запись (commit last_checked) — нарушение идемпотентности GET; (3) ни один endpoint домена не использует `require_role` — нет разграничения admin/analyst/viewer даже при включённой аутентификации; (4) `POST /alerts/{id}/read` существует, но в текущем UI не задействован; (5) `intel_ops`-эндпоинты намеренно возвращают HTTP 200 даже при ошибках (политика модуля, intel_ops.py:4-6), тогда как `watchlists`-эндпоинты используют классические HTTPException (400/404).

**Файлы, на которые опирается разбор (абсолютные пути):**
- /var/www/ai-media-watch/backend/app/routers/watchlists.py
- /var/www/ai-media-watch/backend/app/routers/intel_ops.py
- /var/www/ai-media-watch/backend/app/models.py
- /var/www/ai-media-watch/backend/app/models_ops.py
- /var/www/ai-media-watch/backend/app/models_rules.py
- /var/www/ai-media-watch/backend/app/alerting.py
- /var/www/ai-media-watch/backend/app/routers/rules.py
- /var/www/ai-media-watch/backend/app/security/auth.py
- /var/www/ai-media-watch/backend/app/main.py
- /var/www/ai-media-watch/frontend/app/watchlists/page.tsx
- /var/www/ai-media-watch/frontend/app/ops/page.tsx
- /var/www/ai-media-watch/frontend/components/notifications.tsx
- /var/www/ai-media-watch/frontend/app/entities/[id]/page.tsx


---

## Домен: Дайджесты угроз и уведомления

Домен покрывает периодические аналитические сводки (дайджесты) активности системы и многоканальную рассылку оповещений о критических угрозах. Backend: `backend/app/routers/digests.py` (REST), `backend/app/tasks_digest.py` (Celery), `backend/app/notify.py` (каналы), `backend/app/models_digest.py` (таблица `digests`). Frontend: `frontend/app/digests/page.tsx`. Регистрация Celery beat: `backend/app/celery_app.py:33-43`.

Ключевые [ФАКТ]ы, общие для всего домена:
- Роутер смонтирован через защитный список `_PRODUCTION_ROUTERS` (`backend/app/main.py:87`) с префиксом `/api` (`backend/app/main.py:247-250`). Полные пути: `/api/digests`, `/api/digests/{id}`, `/api/digests/run`, `/api/notify/test`, `/api/notify/status`.
- Frontend обращается через `API_BASE = "/backend/api"` (`frontend/lib/api.ts:8`), то есть реверс-прокси переписывает `/backend/api` → backend `/api`.
- Все эндпоинты домена принципиально graceful: при любой ошибке возвращается JSON с HTTP 200 и `{"ok": false, ...}` (`backend/app/routers/digests.py:10`). HTTP 4xx/5xx из домена напрямую не возвращаются (за исключением ошибок инфраструктуры/auth middleware).
- Ни один эндпоинт домена НЕ объявляет `Depends(require_role(...))` — доступ контролируется только глобальным auth middleware (`backend/app/main.py:198-211`). При `AUTH_ENABLED=false` (дефолт, `backend/app/config.py:28`) актором является синтетический admin (`backend/app/security/auth.py:33-40,237`).
- Мутирующие запросы (POST) логируются `AuditMiddleware` в таблицу `audit_logs` (`backend/app/security/audit.py:100-122`) [ФАКТ]. GET не аудируется.

---

## Функционал 1 — GET /digests (список дайджестов)

### Общая информация
- **Название:** Список дайджестов.
- **Назначение:** Вернуть список сохранённых аналитических сводок, новые сверху.
- **Для кого:** Аналитик/администратор (просмотр сводок угроз). В dev-режиме — синтетический admin.
- **Где расположен:** Endpoint `GET /api/digests` — `backend/app/routers/digests.py:46-59`. Потребитель: `frontend/app/digests/page.tsx:389` через `useApi<DigestsResponse>("/digests")`.

### Бизнес-логика
Решает задачу обзора истории сводок: руководитель/аналитик видит периодические резюме активности (новые дела, критические дела, новые сети, алерты) без необходимости заходить в каждую сущность. Используется при открытии страницы «Дайджесты угроз». Поддерживает процесс регулярного мониторинга и отчётности.

### Пошаговый сценарий
1. **Пользователь** открывает страницу `/digests`.
   - **Интерфейс:** заголовок «Дайджесты угроз», бейдж «N сводок», кнопка «Сформировать сейчас» (`frontend/app/digests/page.tsx:414-427`).
   - **Frontend:** хук `useApi` выполняет `GET /backend/api/digests` с `cache: "no-store"` и `authHeaders()` (`frontend/lib/api.ts:28`).
   - **Backend:** `list_digests(limit=50)` (`digests.py:47`) запрашивает `Digest`, сортировка `created_at DESC`, лимит зажат в диапазон `[1, 200]` (`digests.py:53`).
   - **Сервисы:** только БД (Postgres) через `get_db`.
   - **Передаётся:** query-параметр `limit` (опционально).
   - **Сохраняется:** ничего (read-only).
   - **Проверки:** `max(1, min(limit, 200))` — защита от чрезмерного/нулевого лимита.
   - **Ограничения:** максимум 200 записей за запрос.
2. **Backend** сериализует каждую строку через `_serialize` (`digests.py:31-40`): `id, title, body, period_start, period_end, stats, created_at` (даты в ISO).
3. **Frontend** рендерит карточки `DigestCard`; первая раскрыта по умолчанию (`page.tsx:155`); пустой список → `EmptyState` (`page.tsx:445-450`).

### Техническая реализация
- **API:** `GET /api/digests?limit=<int>`.
- **Тело запроса:** нет.
- **Ответ:** `{"ok": true, "items": [Digest...]}` или при ошибке `{"ok": false, "items": [], "detail": "Ошибка: ..."}`.
- **Валидации (Pydantic):** отсутствуют; `limit: int` — обычный query-param, зажимается вручную.
- **Бизнес-правила:** сортировка по `created_at DESC`, кэп 200.
- **Таблицы/модели:** `digests` (`models_digest.py:15-28`): `id INT PK`, `title String`, `body Text`, `period_start/period_end DateTime NULL`, `stats JSON`, `created_at DateTime index`.
- **Очереди:** нет.
- **События/audit:** нет (GET не мутирует).
- **Интеграции:** нет.

### Sequence Diagram
```
Пользователь -> Страница /digests -> useApi(GET /backend/api/digests)
  -> Backend list_digests -> db.query(Digest).order_by(created_at desc).limit()
  -> Postgres -> [_serialize] -> {ok, items} -> DigestCard[] -> Пользователь
```

### Состояния
- Начальное: `loading=true` (TableSkeleton).
- Промежуточные: данные получены / ошибка.
- Конечное: список карточек, либо EmptyState, либо ErrorState.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| Сбой запроса к БД | БД недоступна / отсутствует таблица `digests` | HTTP 200, `{ok:false, items:[], detail}` (`digests.py:57-59`); Frontend показывает 0 сводок (т.к. `items=[]`) | Поднять БД, выполнить миграцию `create_all` |
| Сетевой сбой fetch | Backend/прокси недоступен | `useApi` ставит `error`; рендерится `ErrorState` (`page.tsx:439`) | Проверить доступность backend |
| HTTP не-2xx (прокси/auth) | Auth middleware при `AUTH_ENABLED=true` без токена | `fetchJson` бросает ошибку → `ErrorState` | Передать валидный bearer-токен |

### Права доступа
Нет `require_role`. При `AUTH_ENABLED=false` — синтетический admin, доступ открыт всем (`auth.py:237`). При `AUTH_ENABLED=true` доступ имеет любой аутентифицированный пользователь (admin/analyst/viewer), т.к. ограничений ролей в эндпоинте нет [ПРЕДПОЛОЖЕНИЕ — зависит от того, навешан ли глобальный auth-guard; в коде эндпоинта guard отсутствует].

### Edge Cases
- Пустые данные: возвращается `items: []` → EmptyState.
- Некорректный `limit` (0, отрицательный, >200): зажимается (`digests.py:53`).
- Потеря соединения с БД: graceful `ok:false`.
- Дубликаты: невозможны (PK `id`).
- Конкурентность: read-only, безопасно.
- Деградация: домен от ключей не зависит на чтении.

### Пример
Запрос `GET /api/digests?limit=50` → `{"ok":true,"items":[{"id":7,"title":"Дайджест за 17.06.2026 — 18.06.2026","body":"Аналитический дайджест...","period_start":"2026-06-17T06:00:00","period_end":"2026-06-18T06:00:00","stats":{"new_cases":12,"critical_cases":3,...},"created_at":"2026-06-18T06:00:01"}]}`.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| Открытие | Заходит на /digests | GET /digests, сортировка, лимит | Список карточек |
| Просмотр | Раскрывает карточку | Локальный state (open) | Текст и stats |
| Пусто | — | `items=[]` | EmptyState |

---

## Функционал 2 — GET /digests/{id} (один дайджест)

### Общая информация
- **Название:** Получить дайджест по ID.
- **Назначение:** Вернуть единичную сводку по идентификатору.
- **Для кого:** Аналитик/администратор.
- **Где расположен:** `backend/app/routers/digests.py:62-72`. Прямого вызова на странице нет — Frontend оперирует уже загруженным списком (`page.tsx`) [ФАКТ: grep не нашёл вызова `/digests/${id}` на frontend]. Endpoint предназначен для прямого/программного доступа.

### Бизнес-логика
Точечное получение конкретной сводки (например, по ссылке/из внешней интеграции). Поддерживает deep-link сценарий и API-доступ.

### Пошаговый сценарий
1. Клиент вызывает `GET /api/digests/{digest_id}`.
   - **Backend:** `db.get(Digest, digest_id)` (`digests.py:66`).
   - Если `None` → `{ok:false, detail:"Дайджест не найден"}` (HTTP 200).
   - Иначе `{ok:true, digest:_serialize(d)}`.
   - **Проверки:** существование записи.
   - **Сохраняется:** ничего.

### Техническая реализация
- **API:** `GET /api/digests/{digest_id}` (path-param `int`).
- **Тело:** нет.
- **Ответ:** `{"ok":true,"digest":{...}}` | `{"ok":false,"detail":"Дайджест не найден"}` | `{"ok":false,"detail":"Ошибка: ..."}`.
- **Валидации:** `digest_id: int` — FastAPI приводит и при нечисловом значении сам вернёт HTTP 422 (до тела функции) [ФАКТ — стандартное поведение FastAPI].
- **Таблицы:** `digests`.
- **Очереди/события/интеграции:** нет.

### Sequence Diagram
```
Клиент -> GET /api/digests/{id} -> Backend get_digest -> db.get(Digest, id)
  -> Postgres -> найдено? -> {ok, digest} | {ok:false, "Дайджест не найден"} -> Клиент
```

### Состояния
- Начальное: запрос с ID.
- Конечное: найден (digest) / не найден / ошибка.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| Дайджест не найден | Нет записи с таким ID | HTTP 200, `{ok:false,"Дайджест не найден"}` | Указать существующий ID |
| Нечисловой ID | `/digests/abc` | HTTP 422 (FastAPI validation) | Передать целое число |
| Сбой БД | БД недоступна | HTTP 200, `{ok:false, detail}` | Восстановить БД |

### Права доступа
Аналогично Функционалу 1 — нет ролевых ограничений в эндпоинте; dev-режим = синтетический admin.

### Edge Cases
- Несуществующий ID → graceful not-found.
- Отрицательный/нулевой ID → валидно для FastAPI (int), вернётся not-found.
- Потеря БД → graceful.
- Дубликаты невозможны (PK).

### Пример
`GET /api/digests/7` → `{"ok":true,"digest":{"id":7,"title":"Дайджест за 17.06.2026 — 18.06.2026",...}}`. `GET /api/digests/999` → `{"ok":false,"detail":"Дайджест не найден"}`.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| Запрос | GET /digests/7 | `db.get(Digest,7)` | digest JSON |
| Нет записи | GET /digests/999 | None | `ok:false` not-found |

---

## Функционал 3 — POST /digests/run (синхронная генерация)

### Общая информация
- **Название:** Сформировать дайджест сейчас.
- **Назначение:** Синхронно собрать активность за 24ч, сохранить `Digest` и вернуть его.
- **Для кого:** Аналитик/администратор (кнопка «Сформировать сейчас»).
- **Где расположен:** Endpoint `backend/app/routers/digests.py:75-95`; UI — кнопка `runNow` (`frontend/app/digests/page.tsx:394-408,419-426`).

### Бизнес-логика
Решает задачу немедленного получения сводки вне расписания beat. Используется когда аналитику нужна актуальная картина «сейчас» (например, после массового импорта дел). Поддерживает процесс ad-hoc отчётности.

### Пошаговый сценарий
1. **Пользователь** нажимает «Сформировать сейчас».
   - **Интерфейс:** кнопка переходит в `running` (спиннер Loader2), `page.tsx:419-426`.
   - **Frontend:** `apiPost("/digests/run", {})` (`page.tsx:398`, `lib/api.ts:35`).
2. **Backend** `run_digest` вызывает `generate_digest()` **напрямую (не через очередь)** (`digests.py:79-81`) [ФАКТ — это вызов функции задачи синхронно, без `.delay()`].
   - `generate_digest` открывает `SessionLocal`, `now=utcnow`, `since=now-24ч` (`tasks_digest.py:194-195`).
   - `_collect_stats` (`tasks_digest.py:61-110`) собирает: `Case.created_at>=since` → new_cases; критические = `severity=="critical"` или `risk_score>=85.0` (`tasks_digest.py:81`); top_categories (топ-5 по числу дел); `Campaign.first_seen>=since` → new_networks; `Alert.created_at>=since` → new_alerts; critical_titles из `c.video.title` или `c.id`.
   - `_fallback_body` строит детерминированный русский текст (`tasks_digest.py:116-155`).
   - `_llm_body` (`tasks_digest.py:158-181`): если `openai_llm.available()` (есть `OPENAI_API_KEY` + пакет `openai`, `openai_llm.py:28-29`) — формирует резюме (`temperature=0.3, max_tokens=700`); при `mode=="real"` склеивает `LLM-текст + "\n\n---\n" + fallback`; иначе возвращает чистый fallback.
   - Сохраняет `Digest(title, body, period_start, period_end, stats)`, commit, refresh, возвращает `{id}`.
3. **Backend (router)** по `id` делает `db.get(Digest, id)` и возвращает `{ok:true, digest:_serialize(d)}` (`digests.py:89-92`). При `id is None` → `{ok:false, detail:"Не удалось сгенерировать дайджест", error}`.
4. **Frontend:** `reload()` перечитывает список (`page.tsx:402`); при `r.ok==false` показывает `runError` (`page.tsx:433-437`).

### Техническая реализация
- **API:** `POST /api/digests/run`.
- **Тело:** `{}` (игнорируется; параметров нет).
- **Ответ:** `{"ok":true,"digest":{...}}` | `{"ok":false,"detail":...,"error":...}`.
- **Валидации Pydantic:** нет (тело не парсится).
- **Бизнес-правила:** окно 24ч; критичность = `severity=="critical"` ИЛИ `risk_score>=85.0`; топ-5 категорий; first 10 critical_titles / network_names.
- **Таблицы:** читает `cases`, `campaigns`, `alerts`; пишет `digests`.
- **Очереди:** задача `generate_digest` зарегистрирована в Celery (`tasks_digest.py:187`), но здесь вызвана **синхронно в процессе API** [ФАКТ] — фактической постановки в очередь нет.
- **События/audit:** POST логируется `AuditMiddleware` в `audit_logs` (`security/audit.py:106`).
- **Интеграции:** OpenAI через `app.providers.openai_llm` (capability-gated). Neo4j/коллекторы не используются.

### Sequence Diagram
```
Пользователь -> Кнопка "Сформировать" -> apiPost(POST /digests/run)
  -> Backend run_digest -> generate_digest() [синхронно]
       -> _collect_stats(db) -> Postgres(cases/campaigns/alerts)
       -> _fallback_body -> _llm_body -> openai_llm.chat() [если ключ есть]
       -> INSERT digests -> commit
  -> db.get(Digest,id) -> {ok, digest} -> reload() списка -> Пользователь
```

### Состояния
- Начальное: `running=false`.
- Промежуточные: `running=true` (спиннер); внутри — сбор stats → построение body (real/fallback) → commit.
- Конечное: новый дайджест сверху списка, `running=false`; либо `runError`.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления (HTTP) |
|---|---|---|---|
| `id is None` | `generate_digest` упал (исключение внутри) | HTTP 200, `{ok:false,"Не удалось сгенерировать дайджест", error}` → runError на UI | Проверить БД/логи `amw.tasks_digest` |
| Дайджест не найден после генерации | Гонка/откат после commit | HTTP 200, `{ok:false,"Дайджест не найден после генерации"}` | Повторить |
| Исключение в router | импорт/БД | HTTP 200, `{ok:false,"Ошибка генерации: ..."}` (`digests.py:93-95`) | Логи |
| LLM недоступен | нет `OPENAI_API_KEY`/пакета/бюджет/rate-limit | Тихая деградация → fallback-текст, дайджест всё равно создаётся | Задать `OPENAI_API_KEY` (опционально) |
| Сбой `_collect_stats` | отсутствует модель/поле | Возвращаются нулевые stats (`tasks_digest.py:108-110`), дайджест с «Значимой активности не зафиксировано» | Проверить схему |

### Права доступа
Нет `require_role`. dev-режим = синтетический admin. При включённом auth — любой аутентифицированный (ограничений нет) [ПРЕДПОЛОЖЕНИЕ].

### Edge Cases
- Пустой период (нет активности): `_fallback_body` пишет «Значимой активности за период не зафиксировано» (`tasks_digest.py:148-154`).
- Кейс без `video`: `critical_titles`/`title` подставляет `c.id` (`tasks_digest.py:85,280`).
- Категория = None: заменяется на «Прочее» (`tasks_digest.py:91`).
- Потеря БД при commit: `rollback`, `{id:None,error}` (`tasks_digest.py:217-221`).
- Дубликаты: каждая генерация создаёт НОВЫЙ дайджест (нет дедупликации по периоду) — повторные нажатия плодят почти идентичные записи [ФАКТ — нет уникального ограничения по `period_start/end`].
- Конкурентные нажатия: UI блокирует повторное (`disabled={running}`), но два клиента могут одновременно создать две записи.
- Деградация LLM: capability-gating — `available()=false` → чистый fallback (`tasks_digest.py:163`). Признак «от модели» на UI определяется наличием разделителя `\n---\n` → бейдж «OpenAI» (`page.tsx:110-112,178-183`).

### Пример
Активность за сутки: 12 новых дел (3 критических, категории «Криптомошенничество» 7, «Фишинг» 5), 1 новая сеть «CryptoLure-RU», 4 алерта. С ключом OpenAI body = деловое резюме + `\n---\n` + табличный fallback; `stats={"new_cases":12,"critical_cases":3,"new_networks":1,"new_alerts":4,"top_categories":[{"category":"Криптомошенничество","count":7},...],"network_names":["CryptoLure-RU"],"critical_titles":["Инвестиции 300% за неделю", ...]}`. Ответ `{ok:true,digest:{id:8,...}}`, карточка с бейджем «OpenAI».

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| Запуск | Кнопка «Сформировать сейчас» | run_digest → generate_digest синхронно | Спиннер |
| Сбор | — | _collect_stats(cases/campaigns/alerts) | stats |
| Текст | — | _llm_body (real/fallback) | body |
| Сохранение | — | INSERT digests, commit | Новый дайджест |
| Отображение | — | reload списка | Карточка сверху |

---

## Функционал 4 — POST /notify/test (тестовое уведомление)

### Общая информация
- **Название:** Отправить тест во все каналы.
- **Назначение:** Проверить корректность настройки каналов рассылкой проверочного сообщения.
- **Для кого:** Администратор/аналитик, настраивающий оповещения.
- **Где расположен:** Endpoint `backend/app/routers/digests.py:101-116`; UI — кнопка «Отправить тест» (`frontend/app/digests/page.tsx:261-274,289-301`).

### Бизнес-логика
Решает задачу верификации интеграций оповещения (Telegram/Email/Webhook) перед эксплуатацией. Используется при первичной настройке и диагностике. Поддерживает процесс эскалации критических угроз (без рабочих каналов алерты не дойдут).

### Пошаговый сценарий
1. **Пользователь** жмёт «Отправить тест» в блоке «Каналы уведомлений».
   - **Интерфейс:** `testing=true`, спиннер (`page.tsx:295-300`).
   - **Frontend:** `apiPost("/notify/test", {})` (`page.tsx:266`).
2. **Backend** `notify_test` импортирует `app.notify` и вызывает `notify.notify_all(subject, text, meta={"type":"test"})` (`digests.py:107-112`).
   - `notify_all` (`notify.py:135-170`): для каждого настроенного канала отправляет.
     - Telegram: при `telegram_bot_token`+`telegram_chat_id` → httpx POST на Bot API `sendMessage` (`notify.py:51-74`).
     - Email: при `smtp_host`+`smtp_from` → smtplib SMTP + опц. STARTTLS/login, получатель `smtp_user or smtp_from` (`notify.py:80-106`).
     - Webhook: при `alert_webhook_url` → httpx POST JSON `{subject,text,meta}` (`notify.py:112-129`).
   - Если ни один канал не настроен → результат `{"channel":"none","ok":false,"detail":"Ни один канал уведомлений не настроен"}` (`notify.py:162-169`).
3. **Backend** возвращает `{ok:true, results:[...], channels: channel_status()}` (`digests.py:113`).
4. **Frontend** показывает результаты по каналам (галочка/предупреждение) и перечитывает статус `reload()` (`page.tsx:267-268,349-378`).

### Техническая реализация
- **API:** `POST /api/notify/test`.
- **Тело:** `{}` (игнорируется).
- **Ответ:** `{"ok":true,"results":[{"channel","ok","detail"}...],"channels":{"telegram","email","webhook"}}` | `{"ok":false,"detail":...,"results":[]}`.
- **Валидации Pydantic:** нет.
- **Бизнес-правила:** отправка только в настроенные каналы; жёсткие таймауты (Telegram/Webhook 10с, Email 15с); текст Telegram обрезается до 4000 символов (`notify.py:60`); детали ошибок обрезаются до 200 символов.
- **Таблицы:** нет (тест ничего не пишет в БД).
- **Очереди:** нет (синхронно).
- **События/audit:** POST логируется в `audit_logs`.
- **Интеграции:** Telegram Bot API (httpx), SMTP (smtplib), произвольный Webhook (httpx). Все ленивые импорты, исключения не пробрасываются (`notify.py:6-8`).

### Sequence Diagram
```
Пользователь -> "Отправить тест" -> apiPost(POST /notify/test)
  -> Backend notify_test -> notify.notify_all(subject,text,meta)
       -> [telegram_configured?] send_telegram -> Telegram API
       -> [email_configured?]    send_email    -> SMTP
       -> [webhook_configured?]  send_webhook  -> Webhook URL
  -> {ok, results, channels} -> рендер результатов + reload(status) -> Пользователь
```

### Состояния
- Начальное: `testing=false, results=null`.
- Промежуточные: `testing=true` (отправка по каналам).
- Конечное: `results` со статусом каждого канала, либо `testError`.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления (HTTP) |
|---|---|---|---|
| Канал не настроен | Нет токена/SMTP/URL | `{channel:"none",ok:false,"Ни один канал... не настроен"}` (200) | Задать настройки канала в config/env |
| Telegram API код ≠200 | Неверный токен/chat_id | `{ok:false,"Telegram API вернул код N: ..."}` (200) | Исправить токен/chat_id |
| SMTP ошибка | Неверный хост/порт/логин/TLS | `{ok:false,"Ошибка Email: ..."}` (200) | Исправить SMTP-настройки |
| Webhook не-2xx/таймаут | Недоступный URL | `{ok:false,"Webhook вернул код N"/"Ошибка Webhook"}` (200) | Проверить URL/доступность |
| Исключение в эндпоинте | импорт notify упал | `{ok:false,detail,results:[]}` (200) (`digests.py:114-116`) | Логи `amw.notify` |
| Сетевой сбой fetch (UI) | backend недоступен | `testError` на UI (`page.tsx:269-271`) | Проверить backend |

### Права доступа
Нет `require_role`. dev = синтетический admin. По смыслу должно быть admin-only (рассылка во внешние каналы), но в коде ограничения отсутствуют [ПРЕДПОЛОЖЕНИЕ — потенциальная недо-защита].

### Edge Cases
- Ни один канал не настроен (дефолт: токены/SMTP пустые, `config.py:53-60`) → один результат `none/false`; UI покажет предупреждение.
- Несколько каналов: результаты по каждому, частичный успех возможен.
- Потеря сети к Telegram/SMTP/Webhook: graceful per-channel `ok:false` с таймаутом.
- Дубликаты: тест можно слать многократно (нет дедупликации) — спам в каналы возможен.
- Конкурентность: UI блокирует кнопку (`disabled={testing}`), но параллельные клиенты не ограничены.
- Деградация: capability-gating по наличию env (`telegram_configured/email_configured/webhook_configured`, `notify.py:27-37`); отсутствие конфигурации = тихая деградация, не ошибка.

### Пример
Настроен только Webhook (`ALERT_WEBHOOK_URL=https://hooks.example/amw`). Нажатие «Отправить тест» → POST на webhook `{"subject":"Тестовое уведомление AI Media Watch","text":"Это проверочное сообщение...","meta":{"type":"test"}}`. Ответ: `{"ok":true,"results":[{"channel":"webhook","ok":true,"detail":"Webhook доставлен (код 200)"}],"channels":{"telegram":false,"email":false,"webhook":true}}`. UI: зелёная галочка у «Webhook».

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| Запуск | Кнопка «Отправить тест» | notify_all по настроенным каналам | Спиннер |
| Доставка | — | httpx/smtplib отправка | per-channel результат |
| Итог | — | возврат results+channels, reload status | Список статусов на UI |

---

## Функционал 5 — GET /notify/status (статус каналов)

### Общая информация
- **Название:** Статус каналов уведомлений.
- **Назначение:** Показать, какие каналы (telegram/email/webhook) настроены.
- **Для кого:** Администратор/аналитик.
- **Где расположен:** Endpoint `backend/app/routers/digests.py:119-132`; UI — компонент `NotificationChannels` (`frontend/app/digests/page.tsx:248-259,310-336`).

### Бизнес-логика
Решает задачу обзора готовности системы оповещений. Используется при открытии страницы и после теста (`reload`). Поддерживает процесс настройки/эксплуатации алертинга.

### Пошаговый сценарий
1. При монтировании `NotificationChannels` → `useApi("/notify/status")` (`page.tsx:249-250`).
   - **Backend:** `notify.channel_status()` возвращает три булевых флага по наличию env-настроек (`notify.py:39-45`).
2. **Frontend** рендерит три карточки с бейджем «Включён»/«Выключен» (`page.tsx:329-332`); при ошибке — текст «Не удалось получить статус каналов».

### Техническая реализация
- **API:** `GET /api/notify/status`.
- **Тело:** нет.
- **Ответ:** `{"ok":true,"channels":{"telegram":bool,"email":bool,"webhook":bool}}` | при ошибке `{"ok":false,"detail":...,"channels":{все false}}` (`digests.py:128-132`).
- **Валидации:** нет.
- **Бизнес-правила:** `telegram = bool(token && chat_id)`; `email = bool(smtp_host && smtp_from)`; `webhook = bool(alert_webhook_url)` (`notify.py:27-37`).
- **Таблицы:** нет.
- **Очереди/события:** нет (GET).
- **Интеграции:** только чтение `settings` — без сетевых вызовов (проверка connectivity не выполняется) [ФАКТ].

### Sequence Diagram
```
Страница -> useApi(GET /notify/status) -> Backend notify_status
  -> notify.channel_status() (чтение settings) -> {ok, channels} -> бейджи -> Пользователь
```

### Состояния
- Начальное: `loading` (бейджи «…»).
- Конечное: «Включён»/«Выключен» по каждому каналу; либо ошибка.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления (HTTP) |
|---|---|---|---|
| Исключение импорта `notify` | сбой модуля | HTTP 200, `{ok:false, все каналы false}` (`digests.py:127-132`) | Логи |
| Сетевой сбой fetch | backend недоступен | `error` в useApi, текст об ошибке (`page.tsx:305-309`) | Проверить backend |

### Права доступа
Нет `require_role`. dev = синтетический admin; иначе любой аутентифицированный [ПРЕДПОЛОЖЕНИЕ].

### Edge Cases
- Все каналы выключены (дефолт) → три «Выключен».
- Частичная конфигурация (например, есть SMTP-хост, нет `smtp_from`) → email=false (требуются оба, `notify.py:31`).
- `notify/status` НЕ проверяет реальную доступность — «Включён» означает лишь наличие конфигурации, не работоспособность [ФАКТ].
- Потеря БД не влияет (не используется).

### Пример
Заданы `TELEGRAM_BOT_TOKEN`+`TELEGRAM_CHAT_ID`, пусто остальное → `{"ok":true,"channels":{"telegram":true,"email":false,"webhook":false}}`. UI: «Telegram — Включён», остальные «Выключен».

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| Открытие блока | Видит «Каналы уведомлений» | GET /notify/status | Бейджи статусов |
| После теста | Жмёт тест | reload() статуса | Обновлённые бейджи |

---

## Функционал 6 — Celery task `generate_digest` (beat «daily-digest»)

### Общая информация
- **Название:** Фоновая генерация дайджеста по расписанию.
- **Назначение:** Раз в сутки (по умолчанию) создавать `Digest` за последние 24ч без участия пользователя.
- **Для кого:** Системная задача; результат потребляют аналитики/admin.
- **Где расположен:** `backend/app/tasks_digest.py:187-223`; расписание — `backend/app/celery_app.py:33-37` (`daily-digest`, `schedule=digest_interval_seconds=86400`, `config.py:62-63`).

### Бизнес-логика
Автоматизирует регулярную аналитическую сводку — основа периодического мониторинга угроз. Активируется только при `digest_enabled=true` (`config.py:62`, `celery_app.py:33`). Beat встроен в worker (`celery -A app.celery_app.celery ... worker -B`) [ФАКТ из docstring `celery_app.py:1-3,25`].

### Пошаговый сценарий
1. **Celery beat** по таймеру ставит задачу `app.tasks_digest.generate_digest` в очередь Redis (`celery_app.py:34-36`).
2. **Worker** исполняет `generate_digest()` — идентичная логика, описанная в Функционале 3 (collect_stats → fallback → llm_body → INSERT digests → commit), но с фактической постановкой через брокер.
3. Возвращает `{id}` в результат Celery (TTL результата 3600с, `celery_app.py:22`).

### Техническая реализация
- **Задача:** `@celery.task(name="app.tasks_digest.generate_digest")`.
- **Брокер/бекенд:** Redis (`celery_app.py:9-13`, `redis_url`, `config.py:14`).
- **Расписание:** `digest_interval_seconds` (дефолт 86400с = сутки).
- **Таблицы:** читает `cases/campaigns/alerts`, пишет `digests`.
- **Сессия:** собственная `SessionLocal()` с `finally: db.close()` (`tasks_digest.py:190,222-223`).
- **Интеграции:** OpenAI (capability-gated), как в Функционале 3.
- **События/audit:** AuditMiddleware не задействован (не HTTP).

### Sequence Diagram
```
Celery beat (таймер) -> Redis(очередь) -> Worker generate_digest
  -> SessionLocal -> _collect_stats -> Postgres
  -> _fallback_body -> _llm_body (openai_llm если ключ) -> INSERT digests -> commit
  -> {id} в result backend (Redis, TTL 3600)
```

### Состояния
- Начальное: задача поставлена в очередь.
- Промежуточные: `task_track_started=true` → STARTED; сбор stats; формирование body.
- Конечное: SUCCESS `{id}` / `{id:None,error}` при сбое.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| Исключение генерации | сбой БД/модели | `rollback`, `{id:None,error}` (`tasks_digest.py:215-221`); задача не падает | Логи `amw.tasks_digest` |
| LLM недоступен | нет ключа/пакета/бюджет/rate-limit | fallback-текст, дайджест создаётся | Опц. задать `OPENAI_API_KEY` |
| Redis недоступен | брокер упал | задача не запускается/не ставится | Поднять Redis |
| `digest_enabled=false` | конфиг | задача в beat не регистрируется (`celery_app.py:33`) | Включить флаг |

### Права доступа
Системная (не пользовательская) — ролей нет. Результат доступен через GET /digests.

### Edge Cases
- Нет активности за 24ч → дайджест «Значимой активности не зафиксировано».
- Накопление дубликатов: ежедневно создаётся новая запись; ретраи/перезапуски могут породить лишние дайджесты (нет идемпотентности по периоду) [ФАКТ].
- Конкуренция с POST /digests/run: оба пишут в `digests` независимо — возможны два дайджеста за близкие периоды.
- Беcконечно растущая таблица `digests` (нет ретеншена/очистки) [ФАКТ].
- Деградация LLM: capability-gating — fallback.

### Пример
В 06:00 UTC beat запускает задачу; за сутки 5 дел, 0 критических, 0 новых сетей, 2 алерта → создаётся `Digest{title:"Дайджест за 17.06.2026 — 18.06.2026", body:"...Новых дел: 5...Критических дел: 0...", stats:{new_cases:5,new_alerts:2,...}}`. На следующий день карточка появляется в списке без действий пользователя.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| Таймер | нет (автоматически) | beat → очередь Redis | Задача поставлена |
| Исполнение | — | collect_stats+body+INSERT | Новый Digest |
| Просмотр | Открывает /digests | GET /digests | Дайджест в списке |

---

## Функционал 7 — Celery task `scan_and_notify` (beat «scan-and-notify»)

### Общая информация
- **Название:** Сканирование и автоматическая рассылка алертов.
- **Назначение:** Каждые 5 минут находить непрочитанные критические алерты и высокорисковые дела, по которым ещё не было уведомления, и рассылать их во все каналы.
- **Для кого:** Системная задача эскалации; адресаты — операторы каналов (Telegram/Email/Webhook).
- **Где расположен:** `backend/app/tasks_digest.py:229-310`; расписание — `celery_app.py:38-41` (`scan-and-notify`, `schedule=300.0` с, при `digest_enabled=true`).

### Бизнес-логика
Ядро автоматической эскалации угроз: гарантирует, что критические алерты и дела с риском ≥ `notify_min_risk` (дефолт 85.0, `config.py:61`) будут разосланы один раз. Состояние «уже уведомлено» хранится в `app_settings` (KV) с префиксом `notified:` (`tasks_digest.py:31,37-55`) — без изменения существующих таблиц.

### Пошаговый сценарий
1. **Beat** каждые 300с ставит задачу `app.tasks_digest.scan_and_notify`.
2. **Worker** открывает `SessionLocal`, читает `min_risk=settings.notify_min_risk`.
3. **Блок 1 — алерты:** выбирает `Alert.is_read==False AND severity=="critical"`, сортировка `created_at DESC`, лимит 50 (`tasks_digest.py:243-250`). Для каждого: ключ `alert:{id}`; если `_is_notified` → пропуск; иначе формирует subject/text, вызывает `notify.notify_all(meta={type:"alert",alert_id,case_id})`, затем `_mark_notified` (`tasks_digest.py:251-266`).
4. **Блок 2 — дела:** выбирает `Case.risk_score>=min_risk`, сортировка `created_at DESC`, лимит 50 (`tasks_digest.py:269-275`). Для каждого: ключ `case:{id}`; дедупликация через `_is_notified`; рассылка `notify_all(meta={type:"case",case_id,risk,category})`; `_mark_notified` (`tasks_digest.py:276-298`).
5. `db.commit()` — фиксирует метки «уведомлено». Возврат `{notified:len(sent), items:sent}` (`tasks_digest.py:300-301`).

### Техническая реализация
- **Задача:** `@celery.task(name="app.tasks_digest.scan_and_notify")`.
- **Расписание:** жёстко 300с (`celery_app.py:40`).
- **Дедупликация:** `app_settings` KV — `AppSetting(key="notified:alert:<id>"/"notified:case:<id>", value=utcnow ISO)` (`tasks_digest.py:47-53`). `_mark_notified` добавляет запись только если её нет.
- **Таблицы:** читает `alerts`, `cases` (+ `videos` через `c.video.title`); пишет `app_settings` (`models.py:156-158`).
- **Бизнес-правила:** только critical непрочитанные алерты; дела с риском ≥ `notify_min_risk`; по ≤50 каждого типа за прогон; ровно одна рассылка на сущность.
- **Очереди:** Redis.
- **Интеграции:** `notify.notify_all` → Telegram/SMTP/Webhook.
- **Аудит:** не HTTP — middleware не пишет.

### Sequence Diagram
```
Celery beat (300с) -> Redis -> Worker scan_and_notify -> SessionLocal
  -> Alert(is_read=false, severity=critical) limit50
       -> для каждого: _is_notified? нет -> notify_all -> каналы -> _mark_notified(app_settings)
  -> Case(risk_score>=min_risk) limit50
       -> для каждого: _is_notified? нет -> notify_all -> каналы -> _mark_notified
  -> commit -> {notified, items}
```

### Состояния
- Начальное: задача в очереди.
- Промежуточные: перебор алертов → перебор дел; per-сущность: новая/уже-уведомлена.
- Конечное: SUCCESS `{notified,items}`; метки в `app_settings` зафиксированы.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| Исключение в цикле | сбой БД/модели | `rollback`, `{notified, items, error}` (`tasks_digest.py:302-308`) — частично отправленные остаются | Логи `amw.tasks_digest` |
| Сбой `_mark_notified` | БД при add | warning, метка не записана → повторная рассылка в след. прогон (риск дубля) (`tasks_digest.py:54-55`) | Проверить `app_settings` |
| Ни один канал не настроен | пустой config | `notify_all` вернёт `none/false`, но метка всё равно ставится → сущность считается «уведомлённой» без реальной доставки (`tasks_digest.py:265,297`) [ФАКТ — потенциальная потеря оповещения] | Настроить каналы ДО запуска beat |
| Канал упал | сеть | per-channel `ok:false`, метка ставится | Проверить канал; повторной отправки не будет |
| Redis недоступен | брокер | задача не исполняется | Поднять Redis |

### Права доступа
Системная задача — ролей нет.

### Edge Cases
- Пусто (нет critical-алертов и риск-дел) → `{notified:0, items:[]}`.
- Дубликаты: предотвращаются метками `notified:*`; но при сбое commit/`_mark_notified` возможна повторная рассылка.
- Метка ставится даже если доставка провалилась или каналов нет → сущность «съедается» без оповещения (см. таблицу ошибок) [ФАКТ — серьёзный edge case].
- `Alert.case_id`/`Case.video` могут быть None → подставляется `'—'`/`c.id` (`tasks_digest.py:258,280`).
- Конкуренция: два прогона/воркера могут одновременно прочитать «не уведомлено» и оба разослать (между select и commit нет блокировки) — окно гонки [ПРЕДПОЛОЖЕНИЕ, основано на отсутствии SELECT FOR UPDATE].
- Изменение порога `notify_min_risk` влияет только на новые прогоны.
- `is_read` алерта — задача его НЕ меняет (читает, но не помечает прочитанным) [ФАКТ].

### Пример
Дело `c-501` с `risk_score=91.2`, категория «Криптомошенничество», ранее не уведомлялось. Прогон в 06:05: `_is_notified("case:c-501")=false` → `notify_all("Высокорисковое дело AI Media Watch", "Инвестиции 300%...\n\nКатегория: Криптомошенничество. Риск: 91.2. Приоритет: high.\n\n<summary>", meta={type:"case",case_id:"c-501",risk:91.2,category:"Криптомошенничество"})` → Webhook доставлен → `AppSetting("notified:case:c-501")` создан → commit. Следующие прогоны это дело пропускают. Возврат `{"notified":1,"items":[{"case_id":"c-501","results":[{"channel":"webhook","ok":true,...}]}]}`.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| Таймер | нет (каждые 5 мин) | beat → очередь | Задача поставлена |
| Алерты | — | select critical/unread, dedup, notify_all | Рассылка алертов |
| Дела | — | select risk≥min, dedup, notify_all | Рассылка дел |
| Метки | — | INSERT app_settings `notified:*`, commit | Защита от повторов |
| Итог | — | возврат {notified,items} | Оповещения доставлены однократно |

---

## Сводные замечания по домену (кросс-функциональные находки)

- **[ФАКТ] Отсутствие ролевой защиты:** ни один из 5 эндпоинтов не использует `require_role` (`digests.py` целиком), хотя `POST /digests/run`, `POST /notify/test` инициируют генерацию/внешнюю рассылку. При `AUTH_ENABLED=true` любой аутентифицированный пользователь (включая `viewer`) может их вызвать. Рекомендуется навесить `Depends(require_role("admin"))` минимум на `/notify/test` и `/digests/run`.
- **[ФАКТ] `/digests/run` исполняет `generate_digest()` синхронно в HTTP-потоке** (`digests.py:81`), а не через `.delay()`. При наличии OpenAI и большом окне это может занимать секунды и блокировать воркер API.
- **[ФАКТ] Метка «уведомлено» ставится независимо от успеха доставки** (`tasks_digest.py:265,297`): если каналы не настроены/упали, критическая угроза будет помечена как разосланная и больше не повторится — риск «тихой потери» оповещения.
- **[ФАКТ] Нет ретеншена/дедупликации `digests`** — таблица растёт бесконечно; повторные `/digests/run` и beat создают почти идентичные записи.
- **[ФАКТ] capability-gating LLM** реализован корректно: `openai_llm.available()` (ключ + пакет) → real-режим со склейкой `LLM + "---" + fallback`; иначе детерминированный fallback (`tasks_digest.py:158-181`); UI отличает источник по разделителю `\n---\n` (`page.tsx:110-112`).
- **[ФАКТ] capability-gating каналов** через наличие env (`notify.py:27-37`); `notify/status` отражает только конфигурацию, не реальную доступность.

Релевантные файлы:
- `/var/www/ai-media-watch/backend/app/routers/digests.py`
- `/var/www/ai-media-watch/backend/app/tasks_digest.py`
- `/var/www/ai-media-watch/backend/app/notify.py`
- `/var/www/ai-media-watch/backend/app/models_digest.py`
- `/var/www/ai-media-watch/backend/app/celery_app.py`
- `/var/www/ai-media-watch/backend/app/config.py`
- `/var/www/ai-media-watch/backend/app/providers/openai_llm.py`
- `/var/www/ai-media-watch/backend/app/security/auth.py`, `/var/www/ai-media-watch/backend/app/security/audit.py`
- `/var/www/ai-media-watch/backend/app/models.py`
- `/var/www/ai-media-watch/frontend/app/digests/page.tsx`
- `/var/www/ai-media-watch/frontend/lib/api.ts`


---

## Домен: Правила алертов, веса риска, журнал аудита

Домен покрывает пользовательский движок правил оповещений (`alert_rules`), настройку весов каналов риск-движка (`app_settings`, ключ `risk_weights`), и объединённый журнал аудита (`audit_logs` + `activity_events`). Все эндпоинты смонтированы из `backend/app/routers/rules.py` через список `_PRODUCTION_ROUTERS` в `backend/app/main.py:90` (`"app.routers.rules"`), с защитным `try/except` (`main.py:247-253`) и префиксом `/api` (`main.py:250`). Роутер объявлен без зависимостей авторизации (`rules.py:27` — `APIRouter(tags=["rules"])`), то есть **ни один эндпоинт домена не использует `require_role`** — это ключевой факт, влияющий на разделы «Права доступа» ниже.

Общая архитектурная заметка [ФАКТ]: почти все эндпоинты этого роутера «graceful» — возвращают HTTP 200 с `{"ok": false, "detail": ...}` вместо исключений (комментарий `rules.py:1-4`), кроме `toggle`/`delete`, которые бросают `HTTPException(404)`.

---

### Функционал 1 — GET /rules (список правил)

#### Общая информация
- **Название:** Список правил оповещений.
- **Назначение:** Вернуть все правила алертов, отсортированные по дате создания (новые сверху).
- **Для кого:** Аналитик/администратор (в dev-режиме — синтетический admin).
- **Где расположен:** Backend `backend/app/routers/rules.py:60-63` (`list_rules`); Frontend — секция `RulesSection` в `frontend/app/rules/page.tsx:73-74` (хук `useApi<{items: Rule[]}>("/rules")`).

#### Бизнес-логика
Решает задачу обзора всех настроенных правил автоматического реагирования на кейсы. Используется при открытии страницы «Правила и риск-движок», а также после каждого создания/переключения/удаления правила (вызов `reload()`). Поддерживает бизнес-процесс настройки автоматизации триажа.

#### Пошаговый сценарий
1. **Пользователь** открывает страницу `/rules`. Интерфейс: `PageHeader` «Правила и риск-движок» (`page.tsx:54-57`) и сетка из секции правил и весов.
2. **Frontend** монтирует `RulesSection`, хук `useApi("/rules")` (`page.tsx:74`) отправляет `GET /api/rules`.
3. **Backend** (`rules.py:61-63`): `db.query(AlertRule).order_by(AlertRule.created_at.desc()).all()`, сериализация через `_rule_dict` (`rules.py:33-45`).
4. **Данные передаются:** нет тела запроса. **Сохраняется:** ничего (read-only).
5. **Интерфейс:** при `loading` — 4 скелетона (`page.tsx:241-246`); при пустом — `EmptyState` «Правил пока нет» (`page.tsx:248-252`); иначе — карточки правил с бейджами категории, порога риска, индикатора, действия, серьёзности, счётчика срабатываний (`page.tsx:266-278`).
- **Проверки/ограничения:** отсутствуют; запрос всегда возвращает массив (возможно пустой).

#### Техническая реализация
- **API:** `GET /api/rules`.
- **Тело запроса:** нет.
- **Структура ответа:** `{"items": [{id, name, category, min_risk, indicator, action, severity, enabled, hits, created_at}]}` (`_rule_dict`, `rules.py:33-45`).
- **Валидации (Pydantic):** нет (нет тела).
- **Бизнес-правила:** сортировка по `created_at desc`.
- **Таблицы/модели:** `alert_rules` → `AlertRule` (`backend/app/models_rules.py:20-32`).
- **Очереди:** нет. **События (audit):** `GET` не мутирующий, `AuditMiddleware` его не логирует (`audit.py:21,106`). **Интеграции:** нет.

#### Sequence Diagram
```
Пользователь -> Браузер (/rules) -> RulesSection.useApi("/rules")
  -> GET /api/rules -> FastAPI list_rules
  -> SQLAlchemy: SELECT * FROM alert_rules ORDER BY created_at DESC
  -> Postgres -> [AlertRule rows] -> _rule_dict[]
  -> {"items":[...]} -> рендер карточек правил -> Пользователь
```

#### Состояния
- **Начальное:** `loading=true` (скелетоны).
- **Промежуточные:** ответ получен → `data.items`.
- **Конечное:** список правил, пустое состояние, или `ErrorState`.

#### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| `ErrorState` на UI | Сетевая ошибка/5xx от `useApi` | Показ `error` (`page.tsx:239-240`) | Проверить доступность backend, повторить |
| Пустой список | Правил нет в БД | `EmptyState` (`page.tsx:248`) | Создать правило |
| Внутренняя ошибка SQL | сбой БД | FastAPI вернёт 500 (нет try/except в `list_rules`) — HTTP 500 | Восстановить БД |

#### Права доступа
[ФАКТ] Эндпоинт без `require_role`. В dev-режиме `AUTH_ENABLED=false` любой запрос проходит как синтетический admin (`auth.py:237-238`). [ПРЕДПОЛОЖЕНИЕ] Так как зависимость авторизации не подключена вовсе, даже при `AUTH_ENABLED=true` чтение списка доступно без токена — авторизация на этот роутер не наложена.

#### Edge Cases
- **Пустые данные:** корректно — `{"items": []}`.
- **Некорректные данные:** не применимо (нет ввода).
- **Потеря соединения:** `useApi` отдаёт `error`, рендерится `ErrorState`.
- **Дубликаты/конкурентные:** список — снимок на момент запроса; параллельное создание просто появится при следующем `reload`.
- **Деградация (capability-gating):** не зависит от ключей/модулей.

#### Пример
GET `/api/rules` → `{"items":[{"id":3,"name":"Критический крипто-риск","category":"Crypto Scam","min_risk":80,"indicator":"usdt","action":"alert","severity":"critical","enabled":true,"hits":2,"created_at":"2026-06-18T09:10:00"}]}`.

#### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Открывает /rules | `GET /api/rules` | Загрузка |
| 2 | Ждёт | SELECT + сериализация | Карточки правил |
| 3 | Видит список | — | Готово |

---

### Функционал 2 — POST /rules (создание правила)

#### Общая информация
- **Название:** Создание правила оповещения.
- **Назначение:** Добавить правило, которое автоматически реагирует на кейсы по категории/порогу риска/индикатору.
- **Для кого:** Аналитик/администратор.
- **Где расположен:** Backend `rules.py:66-88` (`create_rule`); Frontend форма «Новое правило» `page.tsx:147-228`, обработчик `createRule` (`page.tsx:87-120`).

#### Бизнес-логика
Решает задачу настройки автоматического триажа: вместо ручного просмотра аналитик описывает условие (категория + минимальный риск + индикатор) и действие (alert/escalate/notify). Используется при настройке мониторинга. Поддерживает процессы оповещения, эскалации и внешней нотификации.

#### Пошаговый сценарий
1. **Пользователь** заполняет форму: название, категория (select из `CATEGORY_RU`, `page.tsx:169-176`), индикатор (опц.), минимальный риск (ползунок 0–100, шаг 5, `page.tsx:191-199`), действие (alert/escalate/notify, `page.tsx:203-207`), серьёзность (`page.tsx:211-216`).
2. **Frontend проверка:** если `name.trim()` пуст — локальная ошибка «Укажите название правила» (`page.tsx:90-93`), запрос не отправляется.
3. **Frontend** `apiPost("/rules", {name, category||null, min_risk, indicator||null, action, severity})` (`page.tsx:96-103`).
4. **Backend** (`rules.py:67-84`): `name` тримится; если пуст → `{"ok": false, "detail": "Не указано название правила"}`; `action` нормализуется — если не в `("alert","escalate","notify")`, принудительно `"alert"` (`rules.py:71`); `min_risk = float(... or 0.0)`. Создаётся `AlertRule`, `db.add/commit/refresh`.
5. **Сохраняется:** строка в `alert_rules` (поля по `models_rules.py:20-32`, `enabled` по умолчанию `True`, `hits=0`).
6. **Ответ:** `{"ok": true, "rule": _rule_dict(rule)}`. При исключении — `db.rollback()` и `{"ok": false, "detail": "Ошибка создания правила: ..."}` (`rules.py:85-88`).
7. **Frontend:** при `ok=false` показывает `formError`; при успехе сбрасывает форму к дефолтам и `reload()` (`page.tsx:104-114`).
- **Ограничения:** `min_risk` на UI ограничен 0–100; на backend нет верхней/нижней границы (любой float).

#### Техническая реализация
- **API:** `POST /api/rules`.
- **Тело запроса (Pydantic `RuleBody`, `rules.py:51-57`):** `name: str` (обязательное), `category: str|None=None`, `min_risk: float=0.0`, `indicator: str|None=None`, `action: str="alert"`, `severity: str="high"`.
- **Структура ответа:** успех `{"ok": true, "rule": {...}}`; ошибка `{"ok": false, "detail": "..."}`.
- **Валидации:** Pydantic типизация полей; пустое имя ловится вручную (`rules.py:68-70`); `action` whitelisted (`rules.py:71`); `severity` без валидации (любая строка).
- **Бизнес-правила:** дефолт `action="alert"`, `severity="high"`, `enabled=True`.
- **Таблицы:** `alert_rules`.
- **Очереди:** нет. **События/audit:** [ФАКТ] это `POST`, поэтому `AuditMiddleware` пишет строку в `audit_logs` (`actor`, `action="POST"`, `resource="/api/rules"`, `ip`, `detail={status_code, query}`) — `audit.py:106-118`. Доменный `ActivityEvent` здесь НЕ создаётся. **Интеграции:** нет.

#### Sequence Diagram
```
Пользователь -> Форма "Новое правило" -> createRule()
  -> (валидация name на фронте)
  -> POST /api/rules {RuleBody} -> AuditMiddleware (запишет POST после ответа)
  -> create_rule: нормализация action, AlertRule(...), INSERT, COMMIT
  -> Postgres -> {"ok":true,"rule":{...}}
  -> сброс формы + reload() -> GET /api/rules -> обновлённый список
```

#### Состояния
- **Начальное:** форма с дефолтами (`minRisk=50`, `action="alert"`, `severity="high"`).
- **Промежуточные:** `submitting=true` («Создание…»).
- **Конечное:** правило создано (форма сброшена, список обновлён) либо `formError`.

#### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| «Укажите название правила» | пустое имя (фронт) | блок отправки (`page.tsx:90-93`) | заполнить имя |
| `{"ok":false,"detail":"Не указано название правила"}` | пустое имя (backend) | HTTP 200, `ok=false` | заполнить имя |
| `{"ok":false,"detail":"Ошибка создания правила: ..."}` | исключение БД | rollback, HTTP 200 ok=false (`rules.py:85-88`) | проверить БД/значения |
| 422 Unprocessable Entity | `name` отсутствует/неверный тип в JSON | Pydantic 422 | передать корректное тело |
| Неверное `action` | `action` вне whitelist | тихо приводится к `"alert"` (`rules.py:71`) | выбрать корректное действие |

#### Права доступа
[ФАКТ] Без `require_role`; в dev-режиме — синтетический admin. [ПРЕДПОЛОЖЕНИЕ] При `AUTH_ENABLED=true` мутация всё равно не защищена ролями на уровне зависимостей роутера; единственный след — запись `AuditMiddleware` с актором из токена либо `anonymous` (`audit.py:83-97`).

#### Edge Cases
- **Пустые данные:** имя пусто → graceful `ok=false`.
- **Некорректные данные:** `min_risk` строкой, не приводимой к float → `float(...)` бросит исключение → перехват → `ok=false` (`rules.py:85`). Отрицательный/>100 `min_risk` сохранится без ошибки (нет валидации диапазона).
- **Потеря соединения:** `createRule` ловит `err` и пишет в `formError` (`page.tsx:115-117`).
- **Дубликаты:** дублирование имени допускается — нет уникального индекса (`name` лишь `index=True`, `models_rules.py:24`).
- **Конкурентные действия:** независимые INSERT, конфликтов нет.
- **Деградация (capability-gating):** не зависит от ключей.

#### Пример
POST `/api/rules` body `{"name":"Крипто P1","category":"Crypto Scam","min_risk":85,"indicator":"usdt","action":"notify","severity":"critical"}` → `{"ok":true,"rule":{"id":7,"name":"Крипто P1","category":"Crypto Scam","min_risk":85.0,"indicator":"usdt","action":"notify","severity":"critical","enabled":true,"hits":0,"created_at":"2026-06-18T..."}}`. Параллельно в `audit_logs` появляется строка `POST /api/rules`.

#### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Заполняет форму | — | Готова к отправке |
| 2 | Нажимает «Создать» | валидация + POST | submitting |
| 3 | Ждёт | INSERT + audit POST | Правило создано |
| 4 | Видит обновлённый список | reload | Готово |

---

### Функционал 3 — POST /rules/{id}/toggle (включение/выключение)

#### Общая информация
- **Название:** Переключение активности правила.
- **Назначение:** Инвертировать флаг `enabled` правила.
- **Для кого:** Аналитик/администратор.
- **Где расположен:** Backend `rules.py:91-98` (`toggle_rule`); Frontend — переключатель и `toggle(id)` `page.tsx:122-130`, `page.tsx:281-296`.

#### Бизнес-логика
Позволяет временно отключать правило без удаления (правила фильтруются в `evaluate_rules` по `enabled.is_(True)`, `rules.py:141`). Используется при тонкой настройке шумности оповещений.

#### Пошаговый сценарий
1. **Пользователь** кликает тумблер у правила. Интерфейс показывает зелёный (вкл) / серый (выкл) переключатель (`page.tsx:285-295`).
2. **Frontend** `toggle(id)` → `setBusyId(id)` → `apiPost('/rules/${id}/toggle', {})` → `reload()` (`page.tsx:122-130`).
3. **Backend** (`rules.py:92-98`): `db.get(AlertRule, id)`; если `None` → `HTTPException(404, "Правило не найдено")`; иначе `rule.enabled = not rule.enabled`, `db.commit()`.
4. **Сохраняется:** изменённое поле `enabled`.
5. **Ответ:** `{"id": rule.id, "enabled": rule.enabled}`.
- **Проверки:** существование правила.

#### Техническая реализация
- **API:** `POST /api/rules/{rule_id}/toggle`; `rule_id: int` (path).
- **Тело запроса:** пустой объект `{}` (фронт), backend тело не читает.
- **Структура ответа:** `{"id": int, "enabled": bool}`.
- **Валидации:** path-параметр `int` (нечисловой → 422).
- **Бизнес-правила:** простая инверсия булева флага.
- **Таблицы:** `alert_rules`.
- **Очереди:** нет. **События/audit:** [ФАКТ] `POST` → строка в `audit_logs` (`audit.py:106-118`). Доменного `ActivityEvent` нет. **Интеграции:** нет.

#### Sequence Diagram
```
Пользователь -> тумблер -> toggle(id) -> POST /api/rules/{id}/toggle {}
  -> AuditMiddleware (POST) -> toggle_rule: db.get -> enabled=not enabled -> COMMIT
  -> Postgres -> {"id":id,"enabled":bool} -> reload() -> обновлённый тумблер
```

#### Состояния
- **Начальное:** `enabled=true/false`.
- **Промежуточные:** `busyId===id` (тумблер `disabled`).
- **Конечное:** инвертированное `enabled`.

#### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| 404 «Правило не найдено» | id не существует | `HTTPException(404)` (`rules.py:95`) | обновить список |
| 422 | `rule_id` нечисловой | Pydantic/FastAPI 422 | передать целочисленный id |
| 500 | сбой commit | без try/except → HTTP 500 | проверить БД |

#### Права доступа
[ФАКТ] Без `require_role`; dev-режим — синтетический admin. [ПРЕДПОЛОЖЕНИЕ] При `AUTH_ENABLED=true` действие не ограничено ролью на уровне зависимостей.

#### Edge Cases
- **Пустые/несуществующие:** 404.
- **Некорректные данные:** нечисловой id → 422.
- **Потеря соединения:** `finally { setBusyId(null) }` снимет блокировку, но состояние UI может рассинхронизироваться до следующего `reload`.
- **Дубликаты/конкурентные:** двойной клик защищён `busyId` (`page.tsx:283`). Параллельные toggle из двух сессий — последний выигрывает (last-write-wins), без оптимистичной блокировки.
- **Деградация:** не зависит от ключей.

#### Пример
POST `/api/rules/7/toggle` → `{"id":7,"enabled":false}`. Карточка тускнеет (`opacity-60`, `page.tsx:263`).

#### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Клик по тумблеру | POST toggle | busy |
| 2 | Ждёт | инверсия enabled + commit | новое состояние |
| 3 | Видит обновление | reload | Готово |

---

### Функционал 4 — DELETE /rules/{id} (удаление правила)

#### Общая информация
- **Название:** Удаление правила.
- **Назначение:** Безвозвратно удалить правило из БД.
- **Для кого:** Аналитик/администратор.
- **Где расположен:** Backend `rules.py:101-108` (`delete_rule`); Frontend — кнопка корзины и `remove(id)` `page.tsx:132-140`, `page.tsx:297-304`.

#### Бизнес-логика
Удаляет ненужное правило. Используется при чистке устаревших/ошибочных правил.

#### Пошаговый сценарий
1. **Пользователь** кликает корзину. Интерфейс — иконка `Trash2` (`page.tsx:303`). **Подтверждения нет** (нет confirm-диалога).
2. **Frontend** `remove(id)` → `setBusyId(id)` → `apiDelete('/rules/${id}')` → `reload()` (`page.tsx:132-140`).
3. **Backend** (`rules.py:102-108`): `db.get(AlertRule, id)`; если `None` → `HTTPException(404)`; иначе `db.delete(rule)`, `db.commit()`.
4. **Сохраняется:** строка удалена из `alert_rules`.
5. **Ответ:** `{"deleted": rule_id}`.

#### Техническая реализация
- **API:** `DELETE /api/rules/{rule_id}`; `rule_id: int`.
- **Тело запроса:** нет.
- **Структура ответа:** `{"deleted": int}`.
- **Валидации:** path `int`.
- **Бизнес-правила:** жёсткое удаление (hard delete), без каскадов (у `AlertRule` нет FK-связей).
- **Таблицы:** `alert_rules`.
- **Очереди:** нет. **События/audit:** [ФАКТ] `DELETE` → строка в `audit_logs` (`audit.py:106-118`). **Интеграции:** нет.

#### Sequence Diagram
```
Пользователь -> корзина -> remove(id) -> DELETE /api/rules/{id}
  -> AuditMiddleware (DELETE) -> delete_rule: db.get -> db.delete -> COMMIT
  -> Postgres -> {"deleted":id} -> reload() -> правило исчезает из списка
```

#### Состояния
- **Начальное:** правило существует.
- **Промежуточные:** `busyId===id`.
- **Конечное:** правило удалено (либо 404).

#### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| 404 «Правило не найдено» | id отсутствует | `HTTPException(404)` (`rules.py:105`) | обновить список |
| 422 | нечисловой id | FastAPI 422 | корректный id |
| 500 | сбой commit | HTTP 500 | проверить БД |

#### Права доступа
[ФАКТ] Без `require_role`; dev-режим — синтетический admin. [ПРЕДПОЛОЖЕНИЕ] Деструктивное действие не защищено ролью на уровне зависимостей роутера; в проде это потенциальный риск (любой аутентифицированный или, при отсутствии auth, любой клиент может удалять правила).

#### Edge Cases
- **Пустые/несуществующие:** 404.
- **Некорректные:** 422.
- **Потеря соединения:** `finally` снимает `busyId`; правило могло уже удалиться на сервере — следующий `reload` синхронизирует.
- **Дубликаты/конкурентные:** повторный delete уже удалённого → 404. Двойной клик защищён `busyId`.
- **Деградация:** не зависит от ключей. Удаление НЕ влияет на ранее созданные `Alert`/`ActivityEvent` (они хранят только текст имени правила, без FK).

#### Пример
DELETE `/api/rules/7` → `{"deleted":7}`. Карточка исчезает после `reload`.

#### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Клик по корзине | DELETE | busy |
| 2 | Ждёт | delete + commit + audit | удалено |
| 3 | Видит исчезновение | reload | Готово |

---

### Функционал 5 — POST /rules/evaluate (применение правил к кейсу)

#### Общая информация
- **Название:** Применение правил к кейсу.
- **Назначение:** Прогнать все активные правила против указанного кейса и выполнить действия сработавших правил.
- **Для кого:** Аналитик/администратор; [ПРЕДПОЛОЖЕНИЕ] также может вызываться программно из пайплайна обработки кейса (через `case_id`).
- **Где расположен:** Backend `rules.py:128-225` (`evaluate_rules`), вспомогательная `_case_indicators` (`rules.py:114-125`). [ФАКТ] На страницах `rules/page.tsx` и `audit/page.tsx` вызова нет — UI-триггера в этом домене не обнаружено.

#### Бизнес-логика
Ядро автоматизации триажа: для кейса проверяются три условия каждого активного правила и выполняется его действие (создать оповещение / эскалировать кейс / разослать внешние уведомления). Поддерживает процессы реагирования и нотификации.

#### Пошаговый сценарий
1. **Триггер** (UI/программный) передаёт `case_id` как query-параметр.
2. **Backend** `db.get(Case, case_id)`; если `None` → `{"ok": false, "detail": "Кейс не найден", "matched": []}` (`rules.py:136-138`).
3. Формируется список индикаторов кейса `_case_indicators` — собирает строки из `case.indicators` (строки и словари с ключами `value/label/type/name`), все в нижнем регистре (`rules.py:114-125`).
4. Выбираются активные правила `AlertRule.enabled.is_(True)` (`rules.py:141`).
5. Для каждого правила проверяются (`rules.py:144-156`):
   - **Категория:** если `rule.category` задана и `case.category.lower() != rule.category.lower()` → пропуск.
   - **Порог риска:** если `case.risk_score < rule.min_risk` → пропуск.
   - **Индикатор:** если `rule.indicator` задан и его (lower) подстрока не входит ни в один индикатор кейса → пропуск.
6. Для сработавшего правила выполняется действие (`rules.py:158-196`):
   - `alert` → создаётся `Alert(case_id, title="Правило: <name>", detail=..., severity=rule.severity)`; detail «Создано оповещение».
   - `escalate` → `case.analyst_verdict="escalated"`, `case.status="escalated"`; detail «Кейс эскалирован».
   - `notify` → вызывается `notify_all(subject, text, meta={case_id, rule_id})` (`app.notify`, ленивый импорт); результат каналов в `result["channels"]`; при исключении — `ok=false`, detail «Ошибка уведомления: ...».
   - иначе → `ok=false`, «Неизвестное действие».
7. После действия: `rule.hits += 1` и добавляется `ActivityEvent(kind="system", actor="rules-engine", case_id, message="Сработало правило «...» -> <action>", meta={rule_id, action})` (`rules.py:198-208`).
8. Каждое сработавшее правило добавляется в `matched` как `_rule_dict(rule)` + поле `result`.
9. `db.commit()`; при ошибке — rollback и `{"ok": false, "detail": "Ошибка применения правил: ...", "matched": []}` (`rules.py:218-223`).
10. **Ответ:** `{"ok": true, "case_id", "matched": [...], "count": len(matched)}`.

#### Техническая реализация
- **API:** `POST /api/rules/evaluate?case_id=<str>`. [ФАКТ] `case_id` — query-параметр (не тело), т.к. это аргумент функции-эндпоинта без модели.
- **Тело запроса:** нет (всё в query).
- **Структура ответа:** успех `{"ok": true, "case_id", "matched": [{...rule, "result": {action, ok, detail, [channels]}}], "count"}`; ошибки — `{"ok": false, "detail", "matched": []}`.
- **Валидации:** существование кейса; per-rule условия (категория/порог/индикатор).
- **Бизнес-правила:** правило срабатывает при «И» всех трёх условий; пустые `category`/`indicator` означают «любое».
- **Таблицы/модели:** `cases` (`Case`), `alert_rules` (`AlertRule`), `alerts` (`Alert`), `activity_events` (`ActivityEvent`).
- **Очереди (Celery):** нет — выполняется синхронно. **Уведомления `notify`** также синхронны (HTTP/SMTP внутри запроса).
- **События/audit:** [ФАКТ] для каждого срабатывания — `ActivityEvent(kind="system")`; плюс `AuditMiddleware` пишет одну строку `POST /api/rules/evaluate` (`audit.py:106-118`). Оба видны в `GET /audit`.
- **Интеграции (capability-gating):** `notify_all` → Telegram/Email/Webhook в зависимости от конфигурации (`notify.py:135-170`). Если ни один не настроен — возвращается канал `none` с `ok=false` и detail «Ни один канал уведомлений не настроен» (`notify.py:162-169`), но действие правила при этом всё равно считается выполненным и `hits` инкрементируется.

#### Sequence Diagram
```
Триггер -> POST /api/rules/evaluate?case_id=X
  -> AuditMiddleware (POST)
  -> evaluate_rules: db.get(Case) 
       -> _case_indicators(case)
       -> SELECT enabled rules
       -> для каждого: проверка категория/порог/индикатор
            -> action=alert -> INSERT alerts
            -> action=escalate -> UPDATE cases.status/analyst_verdict
            -> action=notify -> notify_all -> Telegram/Email/Webhook
            -> rule.hits++ + INSERT activity_events(kind=system)
       -> COMMIT
  -> Postgres -> {"ok":true,"matched":[...],"count":N} -> Триггер
```

#### Состояния
- **Начальное:** кейс с `risk_score`, `category`, `indicators`; правила активны.
- **Промежуточные:** перебор правил, накопление `matched`, выполнение действий.
- **Конечное:** созданы `Alert`/обновлён `Case`/разосланы уведомления; `hits` увеличены; `ActivityEvent` записаны; commit.

#### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| `{"ok":false,"detail":"Кейс не найден"}` | неверный `case_id` | HTTP 200, matched=[] (`rules.py:138`) | передать существующий id |
| 422 | отсутствует обязательный `case_id` | FastAPI 422 (query required) | передать `case_id` |
| `result.ok=false` «Ошибка уведомления» | сбой `notify_all` | per-rule, остальные правила продолжают (`rules.py:190-193`) | проверить конфиг каналов |
| `result.ok=false` «Неизвестное действие» | `action` вне alert/escalate/notify | per-rule | исправить правило |
| `{"ok":false,"detail":"Ошибка применения правил"}` | сбой commit | rollback, matched=[] (`rules.py:220-223`) | проверить БД |
| `result.ok=false` «Ошибка действия» | исключение при создании Alert/эскалации | per-rule перехват (`rules.py:209-212`) | проверить данные кейса |

#### Права доступа
[ФАКТ] Без `require_role`. dev-режим — синтетический admin. Внутренний актор записей — `"rules-engine"` (`ActivityEvent.actor`, `rules.py:204`), независимо от вызывающего. [ПРЕДПОЛОЖЕНИЕ] При `AUTH_ENABLED=true` мутирующие последствия (эскалация, рассылка) не защищены ролью на уровне зависимостей.

#### Edge Cases
- **Пустые данные:** у кейса нет `indicators` → правила с `indicator` не сработают; правила без `indicator` могут сработать. Нет активных правил → `matched=[]`, `count=0`, `ok=true`.
- **Некорректные данные:** `case.category` пустая → правило с заданной категорией пропускается (`(case.category or "").lower()`). `risk_score=None` трактуется как 0.0 (`case.risk_score or 0.0`).
- **Потеря соединения с каналами уведомлений:** `notify_all` не бросает; вернёт `ok=false` по каналу, но правило всё равно отметится сработавшим, `hits` увеличится.
- **Дубликаты:** повторный вызов evaluate создаст ещё один `Alert` и ещё одну `ActivityEvent` — нет дедупликации; `hits` будет расти.
- **Конкурентные действия:** параллельные evaluate по одному кейсу создадут дубли алертов; инкремент `hits` подвержен гонке (read-modify-write без блокировки).
- **Деградация (capability-gating):** действие `notify` без настроенных каналов деградирует до канала `none` (детерминированный фолбэк, `notify.py:162-169`) — функция не падает.

#### Пример
Кейс `case-123`: `risk_score=88`, `category="Crypto Scam"`, `indicators=["usdt wallet", {"value":"t.me/scam"}]`. Активное правило «Крипто P1» (`category="Crypto Scam"`, `min_risk=85`, `indicator="usdt"`, `action="notify"`, `severity="critical"`). 
POST `/api/rules/evaluate?case_id=case-123`:
- Категория совпала, 88 ≥ 85, "usdt" ∈ "usdt wallet" → сработало.
- `notify_all` (webhook настроен) → `channels=[{"channel":"webhook","ok":true,...}]`.
- `hits` → +1; `ActivityEvent(kind="system", actor="rules-engine", message="Сработало правило «Крипто P1» -> notify")`.
- Ответ: `{"ok":true,"case_id":"case-123","matched":[{...,"result":{"action":"notify","ok":true,"detail":"Уведомления разосланы","channels":[...]}}],"count":1}`.

#### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Передаёт case_id | загрузка кейса | кейс найден |
| 2 | — | сбор индикаторов, выбор активных правил | список правил |
| 3 | — | проверка условий, выполнение действий | matched + Alert/escalate/notify |
| 4 | — | hits++, ActivityEvent, commit | журнал обновлён |
| 5 | Получает ответ | — | matched, count |

---

### Функционал 6 — GET /system/risk-weights (получение весов риск-движка)

#### Общая информация
- **Название:** Текущие веса каналов риск-движка.
- **Назначение:** Вернуть активные веса (с учётом runtime-override) и дефолтные веса.
- **Для кого:** Аналитик/администратор.
- **Где расположен:** Backend `rules.py:231-235` (`get_risk_weights`); Frontend — `RiskWeightsSection` (`page.tsx:320-323`, хук `useApi("/system/risk-weights")`).

#### Бизнес-логика
Даёт аналитику текущую конфигурацию вкладов пяти каналов (речь/OCR/видео/метаданные/сеть) в оценку риска, чтобы тонко настраивать движок. Дефолты используются кнопкой «Сбросить».

#### Пошаговый сценарий
1. **Пользователь** открывает /rules — секция весов загружается параллельно с правилами.
2. **Frontend** `GET /api/system/risk-weights`; при получении кладёт `data.weights` в локальный стейт `weights` (`page.tsx:328-330`).
3. **Backend** (`rules.py:232-235`): ленивый импорт `risk_engine`, возвращает `{"weights": active_weights(), "defaults": WEIGHTS}`.
4. `active_weights()` возвращает копию `_RUNTIME_WEIGHTS` (`risk_engine.py:92-93`); `WEIGHTS` — статические дефолты `{speech:0.28, ocr:0.22, visual:0.18, metadata:0.12, network:0.20}` (`risk_engine.py:68-74`).
5. **Интерфейс:** пять ползунков (0–1, шаг 0.01) с нормализованными процентами `pct(v)=round(v/total*100)` (`page.tsx:334-337,376-397`).

#### Техническая реализация
- **API:** `GET /api/system/risk-weights`.
- **Тело запроса:** нет.
- **Структура ответа:** `{"weights": {speech,ocr,visual,metadata,network}, "defaults": {...}}`.
- **Валидации:** нет.
- **Бизнес-правила:** active = runtime override (после рестарта восстанавливается из `app_settings` ключ `risk_weights`, `main.py:151-168`).
- **Таблицы/модели:** косвенно `app_settings` (источник восстановления); read endpoint не обращается к БД (нет `db` зависимости).
- **Очереди:** нет. **События/audit:** GET — не логируется middleware. **Интеграции:** модуль `risk_engine` (внутренний).

#### Sequence Diagram
```
Пользователь -> /rules -> RiskWeightsSection.useApi("/system/risk-weights")
  -> GET /api/system/risk-weights -> get_risk_weights
  -> risk_engine.active_weights() + WEIGHTS
  -> {"weights":{...},"defaults":{...}} -> ползунки с процентами -> Пользователь
```

#### Состояния
- **Начальное:** `loading` (5 скелетонов, `page.tsx:367-372`).
- **Промежуточные:** `weights` инициализированы из ответа.
- **Конечное:** интерактивные ползунки.

#### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| `ErrorState` | сбой запроса | `page.tsx:365-366` | повторить |
| 500 | сбой импорта `risk_engine` | без try/except → HTTP 500 | проверить модуль |

#### Права доступа
[ФАКТ] Без `require_role`; dev-режим — синтетический admin.

#### Edge Cases
- **Пустые данные:** `_RUNTIME_WEIGHTS` всегда инициализирован копией `WEIGHTS` (`risk_engine.py:79`) — пустого ответа не бывает.
- **Некорректные данные:** не применимо (read).
- **Потеря соединения:** `ErrorState`.
- **Деградация:** не зависит от внешних ключей — `risk_engine` всегда доступен.

#### Пример
GET `/api/system/risk-weights` → `{"weights":{"speech":0.28,"ocr":0.22,"visual":0.18,"metadata":0.12,"network":0.20},"defaults":{...тоже самое...}}`. UI: Речь 28%, OCR 22%, Видео 18%, Метаданные 12%, Сеть 20%.

#### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Открывает /rules | GET weights | загрузка |
| 2 | Ждёт | active_weights + defaults | ползунки |
| 3 | Видит проценты | нормализация на фронте | Готово |

---

### Функционал 7 — POST /system/risk-weights (сохранение весов)

#### Общая информация
- **Название:** Применение и сохранение весов риск-движка.
- **Назначение:** Обновить runtime-веса и персистировать их в `app_settings` для восстановления после рестарта.
- **Для кого:** Аналитик/администратор.
- **Где расположен:** Backend `rules.py:242-260` (`set_risk_weights`); Frontend — `save()` в `RiskWeightsSection` (`page.tsx:339-350`).

#### Бизнес-логика
Позволяет аналитику тюнить вклад каналов; новые оценки риска (`score_case`) будут использовать обновлённые веса без изменения мест вызова (`risk_engine.py:161-162`). Поддерживает калибровку модели.

#### Пошаговый сценарий
1. **Пользователь** двигает ползунки и/или жмёт «Сбросить» (ставит `data.defaults`, `page.tsx:352-354`), затем «Сохранить».
2. **Frontend** `save()` → `apiPost("/system/risk-weights", {weights})` → `reload()` → показ «Сохранено» на 2.5с (`page.tsx:339-350`).
3. **Backend** (`rules.py:243-260`): `risk_engine.set_runtime_weights(body.weights or {})`.
4. `set_runtime_weights` (`risk_engine.py:82-89`): принимает только ключи, существующие в `WEIGHTS` (speech/ocr/visual/metadata/network); каждое значение приводится к float, нечисловое тихо игнорируется; возвращает копию `_RUNTIME_WEIGHTS`.
5. Результат `applied` сохраняется в `app_settings` через `set_setting(db, "risk_weights", json.dumps(applied))` (`rules.py:253-256`, `settings_store.py:14-20`).
6. **Ответ:** `{"ok": true, "weights": applied}`. При сбое применения — `{"ok": false, "detail": "Ошибка применения весов: ..."}` (`rules.py:248-250`); сбой персистинга только логируется, ответ остаётся успешным (`rules.py:257-258`).

#### Техническая реализация
- **API:** `POST /api/system/risk-weights`.
- **Тело запроса (Pydantic `RiskWeightsBody`, `rules.py:238-239`):** `{"weights": dict}`.
- **Структура ответа:** `{"ok": true, "weights": {...}}` либо `{"ok": false, "detail": "..."}`.
- **Валидации:** Pydantic — `weights` обязан быть dict; внутри `set_runtime_weights` фильтрация по whitelist ключей и приведение к float.
- **Бизнес-правила:** нормализация не делается на backend (веса хранятся как есть); проценты считаются только в UI. Веса не обязаны суммироваться в 1.0 — в `score_case` итог обрезается в 0–100 (`risk_engine.py:178`).
- **Таблицы/модели:** `app_settings` → `AppSetting` (key=`risk_weights`, value=JSON-строка) (`models.py:260-264`).
- **Очереди:** нет. **События/audit:** [ФАКТ] `POST` → строка в `audit_logs` (`audit.py:106-118`). Доменного `ActivityEvent` нет.
- **Интеграции:** `risk_engine` (runtime override), `settings_store`.

#### Sequence Diagram
```
Пользователь -> ползунки -> save() -> POST /api/system/risk-weights {weights}
  -> AuditMiddleware (POST)
  -> set_risk_weights: risk_engine.set_runtime_weights(filter+float)
  -> set_setting(db,"risk_weights",json) -> UPSERT app_settings -> COMMIT
  -> {"ok":true,"weights":applied} -> reload() + "Сохранено" -> Пользователь
```

#### Состояния
- **Начальное:** локальные `weights` из GET.
- **Промежуточные:** `saving=true` («Сохранение…»).
- **Конечное:** `_RUNTIME_WEIGHTS` обновлён, `app_settings.risk_weights` записан, «Сохранено».

#### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| `{"ok":false,"detail":"Ошибка применения весов"}` | исключение в set_runtime_weights | HTTP 200 ok=false (`rules.py:248-250`) | проверить тип значений |
| 422 | `weights` не dict / отсутствует | Pydantic 422 | передать `{"weights":{...}}` |
| Молчаливый пропуск ключа | ключ вне whitelist или значение не-float | игнор (`risk_engine.py:84-88`) | использовать корректные ключи speech/ocr/visual/metadata/network |
| Потеря персистинга | сбой `set_setting` | логируется, ответ ok=true (`rules.py:257-258`) | веса применены в runtime, но после рестарта сбросятся — проверить БД |

#### Права доступа
[ФАКТ] Без `require_role`; dev-режим — синтетический admin. [ПРЕДПОЛОЖЕНИЕ] Конфигурация ядра оценки риска не защищена ролью — в проде это чувствительная операция, доступная без проверки роли на уровне роутера.

#### Edge Cases
- **Пустые данные:** `{"weights": {}}` → `set_runtime_weights({})` → веса не меняются, возвращается текущая копия; persist запишет неизменённые веса.
- **Некорректные данные:** лишние ключи / строки игнорируются; отрицательные веса принимаются (нет проверки неотрицательности) — может исказить scoring.
- **Потеря соединения:** `save()` без catch на UI — отклонённый промис всплывёт, но `finally` снимет `saving`. Состояние «Сохранено» не покажется.
- **Дубликаты:** `set_setting` делает upsert по primary key `key` (`settings_store.py:14-20`) — дублей строк не бывает.
- **Конкурентные действия:** два параллельных сохранения — last-write-wins и в `_RUNTIME_WEIGHTS` (процесс-локальная переменная), и в `app_settings`.
- **Деградация:** при отсутствии БД persist падает молча, но runtime-override всё равно применён (детерминированная деградация).
- [ПРЕДПОЛОЖЕНИЕ] `_RUNTIME_WEIGHTS` — переменная уровня процесса; при нескольких воркерах/процессах изменение применится только в том процессе, что обработал POST, до следующего рестарта (когда все процессы перечитают `app_settings`).

#### Пример
POST `/api/system/risk-weights` body `{"weights":{"speech":0.4,"ocr":0.2,"visual":0.1,"metadata":0.1,"network":0.2,"foo":0.9}}` → ключ `foo` отброшен → `{"ok":true,"weights":{"speech":0.4,"ocr":0.2,"visual":0.1,"metadata":0.1,"network":0.2}}`. В `app_settings`: `risk_weights = '{"speech":0.4,...}'`. После рестарта `main.py:161-163` восстановит эти веса.

#### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Двигает ползунки | локальный стейт | предпросмотр % |
| 2 | Жмёт «Сохранить» | POST weights | saving |
| 3 | Ждёт | set_runtime_weights + upsert app_settings | веса применены |
| 4 | Видит «Сохранено» | reload | Готово |

---

### Функционал 8 — GET /audit (журнал аудита)

#### Общая информация
- **Название:** Объединённый журнал аудита.
- **Назначение:** Вернуть слитый и отсортированный по времени список из `audit_logs` (события безопасности — мутирующие HTTP-запросы) и `activity_events` (review/case/system).
- **Для кого:** Администратор/аналитик; страница позиционируется как комплаенс-журнал.
- **Где расположен:** Backend `rules.py:266-329` (`audit`); Frontend — страница `frontend/app/audit/page.tsx` (`load` → `apiGet("/audit")`, `page.tsx:89-105`).

#### Бизнес-логика
Сводит воедино технический аудит (кто/каким методом/какой путь менял) и доменную активность (проверки кейсов, изменения, системные срабатывания), обеспечивая прозрачность и подотчётность (комплаенс крим-разведки). Используется для расследований действий и автоматическом мониторинге (автообновление каждые 15с).

#### Пошаговый сценарий
1. **Пользователь** открывает `/audit`. Интерфейс: заголовок, фильтр по виду (`KIND_OPTIONS`: все/review/case/system, `page.tsx:27-32`), кнопка «Обновить», индикатор «В реальном времени».
2. **Frontend** `load()` при монтировании и смене `kind`; query `?kind=<k>` если выбран (`page.tsx:94-95`). Автообновление каждые `REFRESH_MS=15000` через `load({silent:true})` (`page.tsx:114-118`).
3. **Backend** (`rules.py:267-329`):
   - Нормализует `limit` в диапазон 1–500 (`rules.py:273-276`), дефолт 50.
   - **Блок 1 (`audit_logs`):** ленивый импорт `AuditLog`; `SELECT ... ORDER BY created_at DESC LIMIT limit`; маппинг в `{source:"audit", actor, action, resource, ip, detail, created_at}` (`rules.py:281-296`). При недоступности — пропускается с логом (`rules.py:297-298`).
   - **Блок 2 (`activity_events`):** фильтр `kind in ("review","case","system")`; доп. фильтр по `kind`, если задан; маппинг в `{source:"activity", actor, action:ev.kind, resource:case_id, ip:"", detail:{message, **meta}, created_at}` (`rules.py:301-318`).
   - Если задан `kind`, объединённый список дополнительно фильтруется по `action == kind` (`rules.py:322-324`) — это отсекает записи `source="audit"` (у них `action` = HTTP-метод).
   - Сортировка по `created_at desc`, `None` в конец; срез `[:limit]` (`rules.py:326-329`).
4. **Интерфейс:** таблица Время/Актор/Действие/Ресурс/Детали; бейдж и иконка по `action` через `KIND_META`/`KIND_RU` (`page.tsx:189-218`); `detailText` разворачивает `detail.message` или JSON (`page.tsx:62-75`).

#### Техническая реализация
- **API:** `GET /api/audit?limit=<int>&kind=<str>`.
- **Параметры:** `limit: int = 50` (clamp 1–500), `kind: str|None = None`.
- **Структура ответа:** `{"items": [{source, actor, action, resource, ip, detail, created_at}]}`.
- **Валидации:** `limit` — try/except приведение и clamp (`rules.py:273-276`).
- **Бизнес-правила:** слияние двух источников; сортировка; фильтр по `kind`.
- **Таблицы/модели:** `audit_logs` → `AuditLog` (`security/models.py:36-45`); `activity_events` → `ActivityEvent` (`models.py:209-218`).
- **Очереди:** нет. **События/audit:** GET не логируется. **Интеграции:** опциональный модуль `app.security.models` (capability-gated через try/except).

#### Sequence Diagram
```
Пользователь -> /audit (фильтр kind) -> load() -> GET /api/audit?kind=
  -> audit(): clamp limit
       -> try AuditLog: SELECT audit_logs DESC LIMIT -> items(source=audit)
       -> ActivityEvent: SELECT kind in (review,case,system) [+kind] DESC LIMIT -> items(source=activity)
       -> если kind: фильтр action==kind
       -> sort created_at DESC -> [:limit]
  -> Postgres -> {"items":[...]} -> таблица -> Пользователь
  (каждые 15с) -> load(silent) -> повтор
```

#### Состояния
- **Начальное:** `loading=true` (10 скелетонов, `page.tsx:164-169`).
- **Промежуточные:** `refreshing` (иконка вращается); `items` обновляются.
- **Конечное:** таблица событий / `EmptyState` «Записей нет» / `ErrorState`.

#### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| `ErrorState` «Ошибка загрузки журнала» | сбой `apiGet` | `page.tsx:99-104,162-163` | повторить/проверить backend |
| Пусто | нет записей под фильтр | `EmptyState` (`page.tsx:170-175`) | снять фильтр |
| `audit_logs` недоступна | модуль/таблица security отсутствует | пропуск блока 1, лог info (`rules.py:297-298`) — вернутся только activity | включить security-слой/миграции |
| `activity_events` недоступна | сбой запроса | пропуск блока 2, лог info (`rules.py:319-320`) | проверить БД |
| `limit` некорректный | нечисловой | приводится к 50 (`rules.py:275-276`) | передать число 1–500 |

#### Права доступа
[ФАКТ] Без `require_role`; dev-режим — синтетический admin. [ПРЕДПОЛОЖЕНИЕ] Журнал аудита (включая IP и действия акторов) доступен без проверки роли на уровне роутера — для комплаенс-системы это, как правило, требует ограничения до admin; здесь оно не наложено.

#### Edge Cases
- **Пустые данные:** оба источника пусты → `{"items": []}` → `EmptyState`.
- **Некорректные данные:** `kind` с неизвестным значением (например `ingest`/`alert`) → блок activity отфильтрует по точному совпадению `ev.kind`, но также сработает финальный фильтр `action==kind`; записи `source=audit` всегда отсекаются при любом `kind` (их `action`=POST/PUT/...). [ПРЕДПОЛОЖЕНИЕ] Поэтому при выбранном фильтре технические записи безопасности не отображаются — только при «Все события».
- **Потеря соединения:** `load` ловит и пишет `error`; автообновление продолжит попытки каждые 15с.
- **Дубликаты:** разные источники не дедуплицируются; одно мутирующее действие может дать и `audit`-строку (middleware), и `activity`-строку (доменная) — обе показываются.
- **Конкурентные действия:** автообновление и ручное «Обновить» могут наложиться; используется один общий стейт, последний ответ выигрывает.
- **Деградация (capability-gating):** [ФАКТ] при отсутствии `app.security.models`/таблицы `audit_logs` эндпоинт graceful деградирует до показа только `ActivityEvent` (`rules.py:281-298`) — детерминированный фолбэк.
- **Сортировка по строке ISO:** `it.get("created_at") or ""` — лексикографическая сортировка ISO-времён корректна при единообразном формате (`isoformat()`), но смешивание timezone-aware/naive [ПРЕДПОЛОЖЕНИЕ] может дать неточный порядок (в коде времена naive `func.now()`, риск низкий).

#### Пример
GET `/api/audit?limit=50` → 
```
{"items":[
  {"source":"audit","actor":"anonymous","action":"POST","resource":"/api/rules","ip":"10.0.0.5","detail":{"status_code":200,"query":""},"created_at":"2026-06-18T09:20:01"},
  {"source":"activity","actor":"rules-engine","action":"system","resource":"case-123","ip":"","detail":{"message":"Сработало правило «Крипто P1» -> notify","rule_id":7,"action":"notify"},"created_at":"2026-06-18T09:19:55"}
]}
```
GET `/api/audit?kind=system` → останутся только записи с `action="system"` (audit-строки отфильтрованы).

#### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Открывает /audit | GET /audit | загрузка |
| 2 | Выбирает фильтр kind | GET /audit?kind= | отфильтрованный список |
| 3 | Ждёт/жмёт «Обновить» | слияние audit+activity, сортировка | таблица событий |
| 4 | Автообновление 15с | silent reload | актуальные записи |

---

### Служебная функция — AuditMiddleware (фоновое логирование мутаций)

#### Общая информация
- **Название:** Middleware аудита мутирующих запросов.
- **Назначение:** Записать строку в `audit_logs` после каждого POST/PUT/PATCH/DELETE.
- **Для кого:** Системное (прозрачно для пользователя).
- **Где расположен:** `backend/app/security/audit.py:100-122` (`AuditMiddleware`), helper `write_audit` (`audit.py:33-80`); подключение `main.py:206-211`.

#### Бизнес-логика
Обеспечивает неизменяемый технический след всех изменяющих операций для комплаенса/расследований. Работает для всех мутирующих эндпоинтов приложения (включая POST /rules, /rules/evaluate, /system/risk-weights).

#### Пошаговый сценарий
1. Любой запрос проходит через `dispatch`; ответ формируется `call_next` (`audit.py:103-104`).
2. Если метод ∈ {POST,PUT,PATCH,DELETE} (`audit.py:106`):
   - `_resolve_actor`: из заголовка `Authorization: Bearer <token>` декодирует `sub` через `decode_token`; иначе `"anonymous"` (`audit.py:83-97`).
   - `_client_ip`: `X-Forwarded-For` (первый) или `request.client.host` (`audit.py:24-30`).
   - `write_audit(actor, action=METHOD, resource=path, ip, detail={status_code, query})` (`audit.py:109-118`).
3. `write_audit` создаёт короткоживущую сессию (если `db` не передан), вставляет `AuditLog`, commit; при сбое — rollback и `False`, никогда не бросает (`audit.py:47-80`).

#### Техническая реализация
- **Таблицы/модели:** `audit_logs` → `AuditLog`.
- **События:** сам источник данных для `GET /audit` блок 1.
- **Интеграции:** опционально `decode_token` (`app.security.auth`), `SessionLocal`.
- **Очереди:** нет (синхронно, после ответа).

#### Состояния
- **Начальное:** запрос принят.
- **Промежуточные:** ответ сформирован, метод проверен.
- **Конечное:** строка в `audit_logs` (или тихий пропуск при сбое).

#### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| Не записан аудит | сбой БД/импорта | rollback, лог warning, запрос НЕ ломается (`audit.py:67-74`) | проверить БД/security-модель |
| Middleware не подключён | сбой импорта при старте | лог warning (`main.py:210-211`), приложение работает без аудита мутаций | устранить причину импорта |
| Актор «anonymous» | нет/невалидный токен | пишется `anonymous` (`audit.py:87,97`) | включить AUTH, передать токен |

#### Права доступа
Не применимо (системный компонент). В dev-режиме `AUTH_ENABLED=false` актор почти всегда `anonymous`, т.к. фронт не шлёт bearer.

#### Edge Cases
- **Потеря соединения с БД:** аудит молча не пишется, запрос успешен (намеренно defensive).
- **Деградация (capability-gating):** при отсутствии `app.security.models` — `write_audit` вернёт False (ленивый импорт упадёт), но запрос не пострадает; `GET /audit` тогда покажет только activity.
- **Высокая нагрузка:** [ПРЕДПОЛОЖЕНИЕ] синхронная вставка на каждый мутирующий запрос добавляет latency; нет батчинга/очереди.

#### Пример
POST /api/rules завершился со статусом 200 → строка: `actor="anonymous", action="POST", resource="/api/rules", ip="10.0.0.5", detail={"status_code":200,"query":""}`.

---

### Сводная таблица домена

| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| Просмотр правил | Открыть /rules | GET /rules → SELECT alert_rules | Список правил |
| Создание правила | Заполнить форму, «Создать» | POST /rules → INSERT + audit POST | Новое правило |
| Вкл/выкл правила | Клик тумблера | POST /rules/{id}/toggle → invert enabled | Активность изменена |
| Удаление | Клик корзины | DELETE /rules/{id} → hard delete | Правило удалено |
| Применение | (программно) case_id | POST /rules/evaluate → Alert/escalate/notify + ActivityEvent + hits++ | Действия выполнены |
| Просмотр весов | Открыть /rules | GET /system/risk-weights → active+defaults | Ползунки |
| Сохранение весов | Двигать ползунки, «Сохранить» | POST /system/risk-weights → runtime + app_settings | Веса применены |
| Журнал аудита | Открыть /audit, фильтр | GET /audit → merge audit_logs+activity_events | Таблица событий |
| (фон) Аудит мутаций | любая мутация | AuditMiddleware → INSERT audit_logs | Технический след |

### Ключевые системные наблюдения (привязка к коду)
- [ФАКТ] Ни один эндпоинт домена не использует `require_role` (`rules.py:60,66,91,101,128,231,242,266`), тогда как механизм существует (`auth.py:257-274`). В dev-режиме (`AUTH_ENABLED=false`) — синтетический admin (`auth.py:33-40,237-238`); в проде роутер не покрыт ролевой защитой на уровне зависимостей.
- [ФАКТ] Веса хранятся как процесс-локальный `_RUNTIME_WEIGHTS` + персист в `app_settings` (`risk_engine.py:79`, `rules.py:253-256`), восстановление при старте (`main.py:151-168`).
- [ФАКТ] `evaluate_rules` синхронно вызывает внешние каналы через `notify_all` (без Celery), с детерминированным фолбэком `none` при отсутствии конфигурации (`notify.py:162-169`).
- [ФАКТ] `GET /audit` граципно деградирует до `activity_events`, если security-слой/`audit_logs` недоступны (`rules.py:281-298`).
- [ПРЕДПОЛОЖЕНИЕ] Фильтр `kind` в `/audit` исключает технические записи безопасности (их `action` = HTTP-метод), поэтому записи `source=audit` видны только при «Все события» (`rules.py:322-324`).

Релевантные файлы: `/var/www/ai-media-watch/backend/app/routers/rules.py`, `/var/www/ai-media-watch/backend/app/security/audit.py`, `/var/www/ai-media-watch/backend/app/risk_engine.py`, `/var/www/ai-media-watch/backend/app/settings_store.py`, `/var/www/ai-media-watch/backend/app/models_rules.py`, `/var/www/ai-media-watch/backend/app/security/models.py`, `/var/www/ai-media-watch/backend/app/models.py`, `/var/www/ai-media-watch/backend/app/notify.py`, `/var/www/ai-media-watch/backend/app/main.py`, `/var/www/ai-media-watch/backend/app/security/auth.py`, `/var/www/ai-media-watch/frontend/app/rules/page.tsx`, `/var/www/ai-media-watch/frontend/app/audit/page.tsx`.


---

## Домен: Активное обучение, калибровка риска, комплаенс (лицензии, жалобы)

Разбор привязан к коду: `backend/app/routers/learning.py`, `backend/app/routers/compliance.py`, `backend/app/data/regulators.json`, `backend/app/data/licensed_operators.json`, `frontend/app/learning/page.tsx`, `backend/app/models.py`, `backend/app/main.py`.

Общие факты домена:
- [ФАКТ] Оба роутера монтируются под префиксом `/api` через список `_PRODUCTION_ROUTERS` (`backend/app/main.py:93-94`, `:246-253`). Монтирование «защитное»: при ошибке импорта роутер просто не подключается (`:252-253`).
- [ФАКТ] Ни в одном из endpoint домена нет зависимости авторизации — единственный `Depends` это `get_db` (`learning.py:74,238,380`; `compliance.py:147,305`). Контроль доступа отсутствует на уровне роутера.
- [ФАКТ] Фронтенд обращается к бэкенду через `API_BASE = "/backend/api"` (`frontend/lib/api.ts:8`); GET через `useApi` (`:76`), POST через `apiPost` (`:35`).
- [ФАКТ] Принцип capability-gating: при отсутствии `app.ml.risk_model` learning_queue переходит на эвристику (`learning.py:104-112`); при отсутствии ключа OpenAI комплейнт-генерация переходит на детерминированный шаблон (`compliance.py:330-376`).
- [ФАКТ] Используемые таблицы: `cases` (модель `Case`, `models.py:97-147`), `entities` (`Entity`, `:153-162`), `case_entities` (`CaseEntity`, `:168-174`). Таблица `risk_scores` в коде домена напрямую не используется — расчёты ведутся по полям `risk_*` самой `Case` ([ФАКТ] см. `_CHANNEL_FIELDS` `learning.py:40-46`; [ПРЕДПОЛОЖЕНИЕ] отдельной таблицы `risk_scores` этот домен не читает).

---

## 1. GET /learning/queue — очередь активного обучения

### Общая информация
- Название: Очередь активного обучения (uncertainty sampling).
- Назначение: вернуть непросмотренные кейсы, по которым модель наименее уверена, чтобы разметка дала максимальный прирост качества.
- Для кого: аналитик/ML-инженер (роль не проверяется кодом — [ФАКТ] `learning.py:73-74`).
- Где расположен: endpoint `GET /api/learning/queue` (`learning.py:73-169`); UI — компонент `ActiveLearningQueue` (`frontend/app/learning/page.tsx:285-380`), запрос `/learning/queue?limit=20` (`:286`).

### Бизнес-логика
- Задача: приоритизировать ручную разметку — выбирать кейсы с максимальной неопределённостью (`uncertainty`), а не с максимальным риском. [ФАКТ] сортировка `items.sort(key=...uncertainty, reverse=True)` (`learning.py:161`).
- Когда используется: при работе с моделью риска, перед/во время цикла дообучения (кнопка «Обучить модель» рядом, `page.tsx:316-319`).
- Поддерживает процесс: активное обучение (human-in-the-loop) и контроль качества.

### Пошаговый сценарий
1. Пользователь открывает страницу `/learning`. Frontend: `useApi<QueueResponse>("/learning/queue?limit=20")` (`page.tsx:286`). Backend: запрос всех `Case` c `analyst_verdict == "unreviewed"` (`learning.py:92-96`).
2. Backend нормализует `limit` в диапазон 1..200 (`learning.py:85-87`).
3. Backend пытается лениво импортировать `app.ml.risk_model` (`learning.py:104-112`). Если доступна — для каждого кейса строит контекст `risk_model._ctx_from_case_row(db, case)` и вызывает `predict` (`:123-124`); из `ml_score` считает `p=ml_score/100`, `uncertainty = 1 - 2*|p-0.5|` (`:126-127`).
4. Если ML недоступна или предсказание упало — эвристика по близости риска к 50: `uncertainty = 1 - |risk-50|/50` (`learning.py:135-138`).
5. Для каждого кейса подтягивается `Video` для заголовка (`:144`), формируется элемент с `case_id,title,risk_score,category,uncertainty,analyst_verdict,mode` (`:149-159`).
6. Сортировка по `uncertainty` убыв., обрезка до `limit` (`:161-162`). Ответ `status=ok` (`:164-169`).
7. На интерфейсе каждый элемент — ссылка `/cases/{case_id}` с `RiskPill`, полосой `UncertaintyBar` и категорией (`page.tsx:345-373`).

Проверки/ограничения: фильтр только `unreviewed` (`:95`); `uncertainty` клампится в [0,1] (`:140`); `limit` ограничен 200.

### Техническая реализация
- API: `GET /api/learning/queue?limit=<int>`; query-параметр `limit` (по умолчанию 20, `learning.py:74`). Тела запроса нет.
- Ответ: `{status, mode, count, items[]}`; `items[i] = {case_id,title,risk_score,category,uncertainty,analyst_verdict,mode}` (`:164-169`, `:149-159`). На ошибке загрузки кейсов — `{status:"error",reason,items:[],mode:"fallback"}` с HTTP 200 (`:97-99`).
- Валидаций Pydantic нет (нет body-модели); `limit` валидируется вручную (`:84-87`).
- Бизнес-правила: `_POSITIVE/_NEGATIVE/_REVIEWED_VERDICTS` (`:48-50`); поле `mode` агрегируется до `real` если хоть один кейс получил `real`-предсказание (`:129-130`).
- БД/модели: `Case`, `Video` (lazy import, `:90`).
- Celery: нет. Очередь — это синхронная выборка, не Celery-таска.
- ActivityEvent/audit: в самом endpoint не пишется; глобальный `AuditMiddleware` может логировать запрос ([ПРЕДПОЛОЖЕНИЕ], `main.py:208-212`).
- Интеграции: опционально `app.ml.risk_model` (`:105`), который сам внутри решает real/fallback/disabled (`ml/risk_model.py:45,125`).

### Sequence Diagram
Пользователь -> Страница `/learning` -> Frontend `useApi("/learning/queue?limit=20")` -> Backend `learning_queue()` -> `db.query(Case).filter(unreviewed)` -> (опц.) `risk_model.predict` per case -> расчёт uncertainty -> сортировка/обрезка -> JSON `{items[]}` -> рендер списка с `UncertaintyBar` -> Пользователь видит приоритизированную очередь.

### Состояния
- Начальное: `loading` (скелетоны, `page.tsx:330-335`).
- Промежуточные: `mode=real` (ML) или `mode=fallback` (эвристика); per-item `mode` ∈ {real, risk_heuristic}.
- Конечное: список кейсов; либо `EmptyState` «Очередь пуста» при `items.length===0` (`page.tsx:338-342`).

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| Не удалось загрузить кейсы | Сбой БД/сессии | `{status:"error",reason,items:[]}`, HTTP 200 (`:97-99`) | Проверить подключение к Postgres |
| ML predict упал на кейсе | Ошибка модели/контекста | Лог debug, fallback на эвристику для этого кейса (`:131-138`) | Переобучить/восстановить модель |
| Сетевой сбой фронта | Backend недоступен | `ErrorState` (`page.tsx:336-337`) | Повторить, проверить gateway `/backend` |
| Некорректный limit | Не число | Откат к 20 (`:86-87`) | — |

### Права доступа
- [ФАКТ] Кодом не ограничено — endpoint без auth-зависимости (`:73-74`). При `AUTH_ENABLED=false` (dev) всё равно синтетический admin (`auth.py:12`). Роли admin/analyst/viewer все получают доступ ([ПРЕДПОЛОЖЕНИЕ] — ограничение должно быть на уровне gateway/middleware, в роутере его нет).

### Edge Cases
- Пустые данные: нет `unreviewed` кейсов → `items=[]`, `EmptyState`.
- Все кейсы risk=50 → uncertainty=1.0 у всех; порядок стабилен по вставке.
- ML отсутствует (нет `app.ml`) → `mode=fallback`, эвристика (`:109-111`).
- Конкурентные действия: кейс размечен другим аналитиком между выборкой и кликом → элемент уже не `unreviewed`, но всё ещё в списке текущей выдачи ([ПРЕДПОЛОЖЕНИЕ] устаревшая выдача до перезагрузки).
- Деградация: предсказание упало → молчаливый fallback per-item.

### Пример
3 кейса `unreviewed`: A risk=50, B risk=85, C risk=10, ML недоступна. Uncertainty: A=1.0, B=0.3, C=0.2. Ответ: `{status:"ok",mode:"fallback",count:3,items:[A,B,C]}`. UI: A сверху, полоса 100% красная (`uncertaintyColor>=0.66`, `page.tsx:84-87`).

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Открыть `/learning` | GET `/learning/queue?limit=20` | Запрос отправлен |
| 2 | — | Выборка unreviewed-кейсов | Список кейсов |
| 3 | — | Расчёт uncertainty (ML/эвристика) | Поля uncertainty/mode |
| 4 | Просмотр | Сортировка/обрезка | Топ-20 неуверенных |
| 5 | Клик по кейсу | Переход `/cases/{id}` | Разметка кейса |

---

## 2. GET /cases/{case_id}/explain — объяснимость кейса

### Общая информация
- Название: Объяснимость риска (per-channel + фразы + объекты).
- Назначение: показать вклад каждого канала (речь/OCR/визуал/метаданные/сеть), совпавшие фразы и обнаруженные объекты, плюс русскую сводку.
- Для кого: аналитик (роль не проверяется, `learning.py:237-238`).
- Где: `GET /api/cases/{case_id}/explain` (`learning.py:237-343`). Прямой UI-страницы в `learning/page.tsx` нет ([ПРЕДПОЛОЖЕНИЕ] потребляется на странице кейса `/cases/{id}`).

### Бизнес-логика
- Задача: объяснить, почему кейс получил свой риск — для доверия к скорингу и обоснования вердикта/жалобы.
- Когда: при разборе конкретного кейса.
- Поддерживает: триаж, аудит решений, подготовку доказательной базы.

### Пошаговый сценарий
1. Запрос с `case_id`. Backend: `db.get(Case, case_id)` (`learning.py:247`). Если `None` → `{status:"not_found",...}` (`:260-268`).
2. Получение весов каналов: `active_weights()` (`risk_engine.py:92-93`), при пустых — равные 0.2 (`learning.py:278-279`).
3. Для каждого канала из `_CHANNEL_FIELDS` (`risk_speech/ocr/visual/metadata/network`, `:40-46`) берётся значение поля и `raw=val*weight` (`:284-288`).
4. Считается `contribution_pct = raw/total*100` (`:293`); список каналов сортируется по вкладу (`:303`).
5. Загружается `Video` для транскрипта (`:308`); `_matched_phrases` собирает фразы из `indicators`, `risk_factors` и лексикона `CATEGORY_KEYWORDS` (`:175-234`), top-12 по весу.
6. Из `detected_objects` извлекаются метки/уверенность (`:316-327`).
7. `_build_summary_ru` формирует русскую сводку (`:346-373`). Ответ `status=ok` (`:334-343`).

Проверки: `total>0` иначе вклад 0% (`:293`); значимыми считаются каналы с `contribution_pct>=1.0` (`:352`).

### Техническая реализация
- API: `GET /api/cases/{case_id}/explain`; path-параметр `case_id:str`. Тела нет.
- Ответ: `{status,case_id,risk_score,category,channels[],top_phrases[],objects[],summary_ru}` (`:334-343`). `channels[i]={channel,channel_key,value,weight,contribution_pct}` (`:294-302`); `top_phrases[i]={phrase,weight}` (`:228-232`); `objects[i]={label[,confidence]}` (`:319-327`).
- Валидаций Pydantic нет.
- Бизнес-правила: веса каналов из `active_weights()`; лексикон совпадений по тексту `transcript+summary` в нижнем регистре (`:182-185,221-224`); если категория не в `CATEGORY_KEYWORDS` — берётся объединение всех лексиконов (`:218-220`).
- БД/модели: `Case`, `Video` (`:245`). `entities` здесь не используются.
- Celery: нет. Audit: только глобальный middleware ([ПРЕДПОЛОЖЕНИЕ]).
- Интеграции: `app.risk_engine` (`active_weights`, `CATEGORY_KEYWORDS`) — детерминированный модуль, не OpenAI/Neo4j.

### Sequence Diagram
Пользователь -> Страница кейса -> Frontend GET `/cases/{id}/explain` -> Backend `explain_case()` -> `db.get(Case)` (+`Video`) -> `risk_engine.active_weights()` + `CATEGORY_KEYWORDS` -> расчёт вкладов/фраз/объектов -> `_build_summary_ru` -> JSON -> рендер карточки объяснимости -> Пользователь.

### Состояния
- Начальное: запрос по `case_id`.
- Промежуточные: `not_found` / `error` / `ok`.
- Конечное: `summary_ru` + ранжированные каналы/фразы/объекты.

### Ошибки
| Ошибка | Причина | Реакция | Способ исправления |
|---|---|---|---|
| Кейс не найден | Нет записи в `cases` | `{status:"not_found",...summary_ru:"Кейс ... не найден."}`, HTTP 200 (`:260-268`) | Проверить `case_id` |
| Сбой загрузки | Ошибка БД | `{status:"error",reason,...}`, HTTP 200 (`:248-258`) | Проверить БД |
| Веса не получены | `active_weights` упал | Fallback на равные 0.2 (`:275-279`) | Проверить `risk_engine` |
| Лексикон не загрузился | Импорт `CATEGORY_KEYWORDS` упал | debug-лог, фразы без лексикона (`:225-226`) | Проверить `risk_engine` |

### Права доступа
- [ФАКТ] Без проверки роли (`:237-238`). admin/analyst/viewer — все имеют доступ; dev-режим — синтетический admin.

### Edge Cases
- Все `risk_*`=0 → `total=0`, все `contribution_pct=0`, сводка «Сигналы по каналам слабые либо отсутствуют» (`:361-362`).
- `indicators`/`risk_factors` могут быть строками или dict — оба разобраны (`:189-210`).
- Нет транскрипта/видео → лексикон не совпадёт (text пуст), фразы только из indicators/factors.
- `detected_objects` пуст → `objects=[]`.
- Деградация: explain не зависит от ML-модели и работает всегда детерминированно.

### Пример
Кейс с `risk_speech=80, risk_ocr=40`, остальные 0; веса speech=0.3, ocr=0.2. raw: speech=24, ocr=8, total=32. contribution: speech=75%, ocr=25%. `top_phrases`: ["гарантированный доход"(3.0), "инвестиции"(2.0)]. summary_ru: «Итоговый риск ... Основной вклад дал канал «Речь / транскрипт». Ведущие сигналы: Речь / транскрипт (75.0%), Текст на экране (OCR) (25.0%). Совпавшие ключевые фразы/индикаторы: ...».

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Открыть объяснимость кейса | `db.get(Case)` | Кейс загружен |
| 2 | — | Веса каналов + расчёт вкладов | Ранжир каналов |
| 3 | — | Совпадение фраз/объектов | top_phrases/objects |
| 4 | Чтение | `_build_summary_ru` | Русская сводка |

---

## 3. GET /risk/calibration — калибровка модели риска

### Общая информация
- Название: Калибровка модели риска по вердиктам аналитиков.
- Назначение: оценить precision/accuracy скоринга и предупредить о дрейфе порога.
- Для кого: ML-инженер/руководитель аналитики (роль не проверяется, `learning.py:380`).
- Где: `GET /api/risk/calibration` (`learning.py:379-500`); UI — `CalibrationPanel` (`page.tsx:196-280`), запрос `useApi("/risk/calibration")` (`:197`).

### Бизнес-логика
- Задача: измерить качество модели по «золотому стандарту» — подтверждённым/отклонённым кейсам. [ФАКТ] выборка по `analyst_verdict ∈ {confirmed, escalated, dismissed}` (`:398-402`).
- Когда: периодический контроль качества, перед/после переобучения.
- Поддерживает: governance модели, обоснование переобучения.

### Пошаговый сценарий
1. GET без параметров. Backend: выборка кейсов с проверенными вердиктами (`:398-402`).
2. Порог высокого риска `high_threshold=70.0` (`:393`). Для каждого кейса: positive (confirmed/escalated) или negative (dismissed); подсчёт `confirmed_high/dismissed_high/confirmed_low`, суммы рисков (`:426-443`).
3. `precision = confirmed_high/(confirmed_high+dismissed_high)` (`:447-448`).
4. `accuracy = (confirmed_high + dismissed_low)/reviewed` (`:450-455`).
5. Средние риски подтверждённых/отклонённых (`:457-458`).
6. Формирование текстовой `note`: дрейф при `avg_risk_dismissed>=70` (`:472-476`), либо «ложных больше подтверждений», либо «пропусков N» (`:477-484`).
7. UI: 4 метрики (precision, accuracy, проверено, средний риск), баннер дрейфа (`page.tsx:211-267`), кнопка «Обновить калибровку» (`:273-277`).

Проверки: деноминаторы проверяются на 0 (`:448,455`); `escalated` добавляется в выборку явно (`:400`).

### Техническая реализация
- API: `GET /api/risk/calibration`; параметров нет.
- Ответ: `{status,precision,accuracy,reviewed,confirmed,dismissed,confirmed_high,dismissed_high,confirmed_low,avg_risk_confirmed,avg_risk_dismissed,high_threshold,note}` (`:486-500`).
- Валидаций Pydantic нет.
- Бизнес-правила: `_POSITIVE_VERDICTS={confirmed,escalated}`, `_NEGATIVE_VERDICTS={dismissed}` (`:48-49`); порог 70.
- БД/модели: `Case` (`:396`). [ФАКТ] таблица `risk_scores` не читается — используется `Case.risk_score`/`analyst_verdict`.
- Celery: нет. Audit: глобальный middleware ([ПРЕДПОЛОЖЕНИЕ]).
- Интеграции: нет (чисто аналитика по БД).

### Sequence Diagram
Пользователь -> Страница `/learning` -> Frontend `useApi("/risk/calibration")` -> Backend `risk_calibration()` -> `db.query(Case).filter(verdict in reviewed)` -> подсчёт TP/FP/FN, precision/accuracy -> формирование note -> JSON -> `CalibrationPanel` (метрики + баннер дрейфа) -> Пользователь.

### Состояния
- Начальное: `loading` (4 `CardSkeleton`, `page.tsx:199-207`).
- Промежуточные: `reviewed=0` → note «Недостаточно проверенных кейсов» (`:463-464`).
- Конечное: метрики + опц. предупреждение о дрейфе (`page.tsx:258-267`).

### Ошибки
| Ошибка | Причина | Реакция | Способ исправления |
|---|---|---|---|
| Сбой загрузки кейсов | Ошибка БД | `{status:"error",reason,precision:0,...}`, HTTP 200 (`:403-416`) | Проверить БД |
| Нет проверенных кейсов | Никто не размечал | `reviewed=0`, precision/accuracy=0, поясняющий note | Разметить кейсы |
| denom precision=0 | Нет high-risk среди размеченных | precision=0 (`:448`) | Накопить данные |
| Сетевой сбой фронта | Backend недоступен | `ErrorState` (`page.tsx:208`) | Повторить |

### Права доступа
- [ФАКТ] Без проверки роли (`:380`). Доступно всем ролям; dev — синтетический admin.

### Edge Cases
- Только dismissed-кейсы → confirmed=0, precision=0 (если есть dismissed_high) или 0.
- `avg_risk_dismissed>=70` → баннер дрейфа на фронте (`page.tsx:211-214`) и в note (`:472-476`).
- `confirmed_low>0` → отмечается как «пропуски» (`:481-484`).
- Деградация: не зависит от ML/OpenAI.

### Пример
Размечено 10: 6 confirmed (5 high, 1 low), 4 dismissed (1 high, 3 low). confirmed_high=5, dismissed_high=1, dismissed_low=3, confirmed_low=1. precision=5/6=0.833, accuracy=(5+3)/10=0.8. note: «Проверено 10 ... Точность (precision) по порогу 70: 83.3%. Пропусков ...: 1.»

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Открыть `/learning` | GET `/risk/calibration` | Запрос отправлен |
| 2 | — | Выборка размеченных кейсов | Набор для оценки |
| 3 | — | Расчёт precision/accuracy | Метрики |
| 4 | Просмотр | Проверка дрейфа | Баннер/note |
| 5 | «Обновить калибровку» | reload (`page.tsx:274`) | Перерасчёт |

---

## 4. GET /cases/{case_id}/license-check — проверка лицензирования

### Общая информация
- Название: Проверка лицензирования оператора по кейсу.
- Назначение: определить, относится ли упомянутый бренд к лицензированным операторам, выявить бренды высокого риска и юрисдикцию.
- Для кого: комплаенс-аналитик (роль не проверяется, `compliance.py:147`).
- Где: `GET /api/cases/{case_id}/license-check` (`compliance.py:146-209`). Использует `regulators.json`, `licensed_operators.json`.

### Бизнес-логика
- Задача: для лицензируемых категорий (гэмблинг/инвестиции/пирамиды/крипто, `_LICENSABLE` `:56`) проверить наличие бренда в белом списке и отсутствие брендов высокого риска.
- Когда: при оценке потенциального нарушения, перед формированием жалобы.
- Поддерживает: комплаенс-вердикт, выбор регулятора.

### Пошаговый сценарий
1. GET с `case_id`. Backend: `db.get(Case, case_id)` (`:148`). Если нет — `{licensed:None, verdict:"Кейс не найден", brands:[], jurisdiction:_jurisdiction("")}` (`:149-156`).
2. Определение страны: из `Account` кейса (через `Video.account_id`, `:126-131`) либо `case.country` (`:159`); юрисдикция через `regulators.json` (`_jurisdiction`, `:115-123`).
3. Извлечение брендов: из `detected_objects` (метки «Бренд:/Brand:», `:89-101`) и из текста summary/category/indicators по совпадению со списками операторов (`:104-111`).
4. Если категория не лицензируемая → `verdict:"Лицензирование неприменимо ..."`, `licensed:None` (`:169-179`).
5. Иначе: `in_licensed` = бренды из белого списка (`:184`); `licensed = bool(in_licensed) and not high_risk_match` (`:185`).
6. Вердикт: лицензирован / «бренды высокого риска: …» / «бренд отсутствует в реестре» (`:187-198`). Ответ `:200-209`.

Проверки: регистронезависимое сравнение брендов (`:165,184`); если брендов нет — считается нелицензионным (нет подтверждения легальности, `:181-183`).

### Техническая реализация
- API: `GET /api/cases/{case_id}/license-check`; path `case_id:str`. Тела нет.
- Ответ: `{case_id,category,category_ru,licensed,verdict,brands,high_risk_match,jurisdiction}` (`:200-209`); `jurisdiction={country,regulator,url}` (`:118-123`).
- Валидаций Pydantic нет.
- Бизнес-правила: `_LICENSABLE` (`:56`); белый список и `high_risk_brands` из `licensed_operators.json` (`:63-68`).
- БД/модели: `Case`, `Video`, `Account` (`:23`); `_account_for_case` (`:126-131`). `entities` тут не используются.
- Celery: нет. Audit: глобальный middleware ([ПРЕДПОЛОЖЕНИЕ]).
- Интеграции: статические JSON-справочники (`_load_json`, `:35-45`). Нет OpenAI/Neo4j.

### Sequence Diagram
Пользователь -> (страница кейса) -> Frontend GET `/cases/{id}/license-check` -> Backend `license_check()` -> `db.get(Case)` -> `_account_for_case` (Video->Account) -> `_jurisdiction(country)` (regulators.json) -> `_extract_brands` (detected_objects+текст / licensed_operators.json) -> сопоставление со списками -> JSON `{licensed,verdict,...}` -> Пользователь.

### Состояния
- Начальное: запрос по `case_id`.
- Промежуточные: «не найден» / «неприменимо» / лицензируемая ветка.
- Конечное: `licensed ∈ {true,false,null}` + текстовый verdict.

### Ошибки
| Ошибка | Причина | Реакция | Способ исправления |
|---|---|---|---|
| Кейс не найден | Нет в `cases` | `{licensed:null, verdict:"Кейс не найден"}`, HTTP 200 (`:149-156`) | Проверить `case_id` |
| Справочник не загрузился | Ошибка чтения JSON | `_load_json` вернёт `{}` (warning, `:39-41`); все бренды «не в реестре» | Проверить файлы `data/*.json` |
| Категория не лицензируема | `category ∉ _LICENSABLE` | `licensed:null`, «неприменимо» (`:169-179`) | — |
| Бренды не определены | Нет меток/совпадений | `licensed:false`, «отсутствует в реестре» (`:197-198`) | Дообогатить кейс |

### Права доступа
- [ФАКТ] Без проверки роли (`:147`). Все роли; dev — синтетический admin. [ПРЕДПОЛОЖЕНИЕ] комплаенс-вердикты чувствительны — желательно ограничение analyst/admin (в коде отсутствует).

### Edge Cases
- Бренд одновременно в `licensed` и `high_risk` → `high_risk_match` непуст ⇒ `licensed=false` (правило `:185`).
- Неизвестная страна → `regulators.DEFAULT` («Локальный регулятор», `:117-118`, regulators.json:11).
- detected_objects содержит и dict, и строки — оба разобраны (`:91-94`).
- Деградация: при пустых JSON всё помечается нелицензионным (консервативно).

### Пример
Кейс категории `Illegal Gambling`, страна `KZ`, в `detected_objects` метка «Бренд: 1xBet». brands=["1xBet"], high_risk_match=["1xBet"], licensed=false. jurisdiction: {country:"KZ", regulator:"Комитет по делам игорного бизнеса", url:"https://www.gov.kz"} (regulators.json:3). verdict: «Вероятно нелицензионный — обнаружены бренды высокого риска: 1xBet».

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Запрос license-check | `db.get(Case)` | Кейс загружен |
| 2 | — | Определение страны/юрисдикции | Регулятор |
| 3 | — | Извлечение брендов | Список брендов |
| 4 | — | Сопоставление со списками | licensed/verdict |

---

## 5. POST /cases/{case_id}/complaint — генерация официальной жалобы

### Общая информация
- Название: Генерация жалобы/обращения (в платформу или регулятору).
- Назначение: сформировать официальный текст жалобы по доказательной базе кейса, через OpenAI или детерминированный шаблон.
- Для кого: комплаенс-аналитик/юрист (роль не проверяется, `compliance.py:304-309`).
- Где: `POST /api/cases/{case_id}/complaint` (`compliance.py:304-391`).

### Бизнес-логика
- Задача: автоматизировать подготовку обращения с фактами кейса (риск, признаки, бренды, цифровые следы) под адресата `platform`/`regulator`.
- Когда: после подтверждения нарушения/проверки лицензии.
- Поддерживает: эскалацию, взаимодействие с площадками и регуляторами.

### Пошаговый сценарий
1. POST с body `{target}` (необяз.). `target` нормализуется к `platform`/`regulator`, дефолт `platform` (`:310-312`).
2. `db.get(Case, case_id)` (`:314`); если нет — `{text:"Кейс не найден.", mode:"fallback"}` (`:315-322`).
3. `_gather_evidence` собирает доказательства: account/video/brands/entities/indicators (`:219-240`); юрисдикция по стране (`:325`).
4. Лениво импортируется `app.providers.openai_llm`; если `available()` (есть ключ и пакет, `openai_llm.py:28-29`) — формируется system+user prompt по `target` и вызывается `chat(...,temperature=0.2,max_tokens=900)` (`:331-367`). При `mode=="real"` и непустом тексте — `mode="real"` (`:368-369`).
5. Иначе/при ошибке — `_fallback_complaint` (детерминированный русский шаблон, `:243-301`), `mode="fallback"` (`:374-376`).
6. Ответ с `text`, `mode`, `jurisdiction`, кратким `evidence` (`:378-391`).

Проверки: `target` ограничен двумя значениями (`:311-312`); любые исключения LLM перехватываются (`:371-372`).

### Техническая реализация
- API: `POST /api/cases/{case_id}/complaint`; body `ComplaintRequest{target: "platform"|"regulator"=…}` (`:215-216`); body опционально (`body: ComplaintRequest | None`, `:307`).
- Ответ: `{case_id,target,jurisdiction,text,mode,evidence{category_ru,risk,severity,brands,entities}}` (`:378-391`).
- Валидация Pydantic: `ComplaintRequest` (единственная модель домена, `:215-216`); недопустимый `target` мягко сводится к `platform` (`:311-312`).
- Бизнес-правила: разные system-prompt для regulator/platform (`:335-350`); fallback-шаблон с адресатом, фактами, индикаторами, цифровыми следами (`:243-301`).
- БД/модели: `Case`, `Video`, `Account`, `Entity`, `CaseEntity` (`:23`); `_entities_for_case` join по `case_entities` (`:133-140`) — таблица `entities` используется здесь.
- Celery: нет (синхронный вызов LLM с таймаутом 30s, `openai_llm.py:38`).
- Audit/ActivityEvent: в endpoint не пишется; глобальный middleware ([ПРЕДПОЛОЖЕНИЕ], `main.py:208-212`).
- Интеграции: OpenAI через `app.providers.openai_llm` (capability-gated `available()`/`chat`, `openai_llm.py:28-70`).

### Sequence Diagram
Пользователь -> (UI кейса) -> Frontend `apiPost("/cases/{id}/complaint",{target})` -> Backend `generate_complaint()` -> `db.get(Case)` -> `_gather_evidence` (Video/Account/Entity via CaseEntity) -> `_jurisdiction` -> [если ключ есть] `openai_llm.chat(sys,usr)` иначе `_fallback_complaint` -> JSON `{text,mode}` -> рендер текста жалобы -> Пользователь.

### Состояния
- Начальное: POST с target.
- Промежуточные: `mode=real` (LLM сгенерировал) или `mode=fallback`.
- Конечное: текст жалобы + evidence-сводка.

### Ошибки
| Ошибка | Причина | Реакция | Способ исправления |
|---|---|---|---|
| Кейс не найден | Нет в `cases` | `{text:"Кейс не найден.",mode:"fallback"}`, HTTP 200 (`:315-322`) | Проверить `case_id` |
| OpenAI недоступен | Нет ключа/пакета | `available()=false` → fallback-шаблон (`:334,374-376`) | Задать `OPENAI_API_KEY` |
| Сбой вызова LLM | Сеть/исключение | warning-лог, fallback (`:371-376`) | Проверить провайдера |
| Невалидный target | Не platform/regulator | Свести к `platform` (`:311-312`) | — |
| Пустой ответ LLM | `text` пустой | fallback (`:374-376`) | Повторить |

### Права доступа
- [ФАКТ] Без проверки роли (`:304-309`). Все роли; dev — синтетический admin. [ПРЕДПОЛОЖЕНИЕ] генерация официальных обращений — действие повышенной ответственности, ограничение должно быть вне роутера.

### Edge Cases
- Нет entities/brands → в шаблоне «не выявлены»/«не идентифицированы» (`:246-250`).
- Нет account/video → платформа/аккаунт/url пустые, поля опускаются (`:279-284`).
- Дубликаты вызовов: endpoint идемпотентен по чтению (ничего не сохраняет в БД) — повторный POST просто генерирует новый текст ([ФАКТ] нет записи результата в БД).
- Конкурентность: безопасно — read-only по кейсу.
- Деградация: при отсутствии ключа — полноценный детерминированный документ на русском (`:243-301`).
- LLM «фантазии»: prompt требует «только предоставленные факты» (`:340-341,345-350`), но контроль слабый ([ПРЕДПОЛОЖЕНИЕ] возможны неточности в real-режиме).

### Пример
POST `/cases/C-100/complaint` body `{"target":"regulator"}`, ключа OpenAI нет, страна KZ, категория `Illegal Gambling`, бренд 1xBet, entity website: t.me/scam. mode=fallback. Текст начинается: «В Комитет по делам игорного бизнеса\n(https://www.gov.kz)\n\nОБРАЩЕНИЕ о признаках противоправной деятельности…», далее категория «Нелегальный гэмблинг», риск «X/100», бренды «1xBet», цифровые следы «website: t.me/scam», ID дела «C-100».

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Запросить жалобу (target) | `db.get(Case)` | Кейс загружен |
| 2 | — | `_gather_evidence` + юрисдикция | Доказательная база |
| 3 | — | OpenAI `chat` либо шаблон | Текст жалобы |
| 4 | Чтение/копирование | Возврат `{text,mode,evidence}` | Готовое обращение |

---

## Сводные замечания по домену
- [ФАКТ] Все 5 endpoint никогда не возвращают HTTP 500 для штатных проблем — деградируют в JSON с HTTP 200 (`learning.py:6-8`; `compliance.py:2-3`; примеры обработчиков ошибок `learning.py:97-99,248-258,403-416`; `compliance.py:149-156,315-322`).
- [ФАКТ] Capability-gating подтверждён: ML для `learning_queue` (`learning.py:104-138`), OpenAI для `complaint` (`compliance.py:330-376`); `explain`, `calibration`, `license-check` полностью детерминированы.
- [ФАКТ] Таблицы домена: `cases` (везде), `entities`+`case_entities` (только `complaint` через `_entities_for_case`). Таблица `risk_scores` этим доменом не используется — per-channel риск хранится в полях `Case.risk_*` (`models.py:114-118`).
- [ПРЕДПОЛОЖЕНИЕ] Отсутствие RBAC в роутерах домена — потенциальный пробел: чувствительные операции (комплаенс-вердикт, генерация официальных жалоб) доступны любой аутентифицированной роли, а в dev (`AUTH_ENABLED=false`) — синтетическому admin без аутентификации (`auth.py:12`).

Релевантные файлы: `/var/www/ai-media-watch/backend/app/routers/learning.py`, `/var/www/ai-media-watch/backend/app/routers/compliance.py`, `/var/www/ai-media-watch/backend/app/data/regulators.json`, `/var/www/ai-media-watch/backend/app/data/licensed_operators.json`, `/var/www/ai-media-watch/frontend/app/learning/page.tsx`, `/var/www/ai-media-watch/backend/app/models.py`, `/var/www/ai-media-watch/backend/app/main.py`, `/var/www/ai-media-watch/backend/app/risk_engine.py`, `/var/www/ai-media-watch/backend/app/ml/risk_model.py`, `/var/www/ai-media-watch/backend/app/providers/openai_llm.py`, `/var/www/ai-media-watch/frontend/lib/api.ts`.


---

## Домен: Командный центр, аналитика, живой поток (SSE)

Домен охватывает три read-only HTTP-эндпоинта backend (`GET /api/dashboard`, `GET /api/analytics`, `GET /api/stream`), две frontend-страницы (`/` и `/analytics`) и три служебных компонента (`LiveTicker`, графики `charts.tsx`/`widgets.tsx`, `CommandPalette`). Это «витринный» слой: он не изменяет данные, а агрегирует и стримит то, что произвели коллекторы/ингест/ревью-воркфлоу.

Базовая инфраструктура, общая для всего домена:
- [ФАКТ] Все роутеры монтируются с префиксом `/api` (`backend/app/main.py:223-244`: `app.include_router(router, prefix="/api")`), поэтому реальные пути — `/api/dashboard`, `/api/analytics`, `/api/stream`.
- [ФАКТ] Frontend ходит к backend через прокси-rewrite Next.js: `source: "/backend/:path*"` → `BACKEND_INTERNAL_URL` (`frontend/next.config.*:6-10`), а `API_BASE = "/backend/api"` (`frontend/lib/api.ts:8`). Итог: `useApi("/dashboard")` → `/backend/api/dashboard` → backend `/api/dashboard`.
- [ФАКТ] Ни один из трёх эндпоинтов не объявляет auth-зависимость — только `Depends(get_db)` (`dashboard.py:18`, `analytics.py:17`) или вообще ничего (`stream.py:49-50`). Зависимостей `get_current_user`/`require_role` нет (подтверждено grep: совпадений в этих файлах нет).
- [ФАКТ] Роли системы: `ROLES = ("admin","analyst","viewer")` (`security/auth.py:31`); при `AUTH_ENABLED=false` (дефолт, `config.py:28`) `get_current_user`/`require_role` короткозамыкаются на синтетического admin (`security/auth.py:8-9,33-40,237`).

---

# Функционал 1 — Эндпоинт `GET /api/dashboard`

### Общая информация
- **Название:** Сводка командного центра (executive dashboard).
- **Назначение:** Вернуть единым ответом KPI, четыре набора данных для графиков и четыре виджета-списка для главной страницы.
- **Для кого (роль):** Все аутентифицированные роли (admin/analyst/viewer); при выключенной авторизации — кто угодно (см. Права доступа).
- **Где расположен:** `backend/app/routers/dashboard.py:17-141`, функция `dashboard()` и хелпер `_case_card()` (`dashboard.py:129-141`). Потребитель — `frontend/app/page.tsx:50`.

### Бизнес-логика
- [ФАКТ] Решает задачу «один взгляд на оперативную обстановку»: сколько проанализировано видео, сколько кейсов высокого/критического риска, активных расследований, мошеннических сетей, подозрительных аккаунтов, извлечённых сущностей и оценочного охвата (`dashboard.py:30-39`).
- [ФАКТ] Поддерживает процессы триажа (виджеты `critical_alerts`, `recent_cases`), приоритизации сетей (`emerging_threats`) и аккаунт-разведки (`top_risk_accounts`) — `dashboard.py:90-110`.
- Используется при каждом открытии главной страницы; данные пересчитываются на лету при каждом запросе (кэша нет).

### Пошаговый сценарий
1. **Пользователь** открывает `/` в браузере.
   - **Интерфейс:** заголовок «Командный центр» + бейдж «Синхронизация: в реальном времени» (`page.tsx:54-62`), сразу под ним `LiveTicker` (`page.tsx:65`).
   - **Frontend:** `useApi<DashboardData>("/dashboard")` (`page.tsx:50`) ставит `loading=true`, рисует 8 `CardSkeleton` для KPI и `Skeleton` для графиков/виджетов (`page.tsx:101-102,122-124` и далее).
   - **Backend:** не вызывается, пока fetch не уйдёт.
2. **Frontend** выполняет `GET /backend/api/dashboard` (`lib/api.ts:28-33`, `cache: "no-store"`).
   - **Backend:** входит в `dashboard()`, открывает сессию через `Depends(get_db)`.
3. **Backend** считает KPI: `total_videos` (`dashboard.py:19`), загружает все кейсы `db.query(Case).all()` (`:20`), вычисляет `high_risk` (risk_score≥70), `critical` (severity=="critical"), `active` (status in open/in_review/escalated), `networks`=count(Campaign), `accounts`/`suspicious_accounts` (avg_risk≥60), `entities`=count(Entity), `reach`=`SUM(Video.views)` через `coalesce(...,0)` (`:21-28`).
   - **Проверки/ограничения:** пороги риска и статусов захардкожены; `reach` защищён от NULL.
4. **Backend** строит графики:
   - `threat_trend` — кейсы по дням от min до max даты, обрезка `[-30:]` (`:42-62`).
   - `fraud_categories` — `Counter(c.category)` → `most_common()` (`:65-66`).
   - `risk_distribution` — 4 русскоязычные полосы по порогам 85/70/45 (`:69-79`).
   - `daily_activity` — видео по `publish_date`, отсортировано, обрезка `[-14:]` (`:82-87`). Здесь второй полный проход `db.query(Video).all()`.
5. **Backend** собирает виджеты: `critical_alerts` (severity=="critical", сорт по risk desc, `[:6]`), `recent_cases` (сорт по created_at desc, `[:6]`), `top_accounts` (Account по avg_risk desc, limit 6), `emerging` (Campaign по risk desc, limit 5) (`:90-110`). Для карточек кейса `_case_card()` делает `db.get(Video, c.video_id)` (N запросов).
6. **Backend** возвращает JSON `{kpis, charts{...}, widgets{...}}` (`:112-126`).
7. **Frontend** раскладывает данные: KPI с RU-лейблами через `KPI_LABELS_RU` (`page.tsx:22-31,103-109`); графики `ThreatTrendChart`/`RiskDonut`/`CategoryBarChart`/`ActivityBars` (`charts.tsx`); виджеты со ссылками на `/cases/{id}`, `/campaigns/{id}`, `/accounts/{id}`. Глобальный баннер «Уровень угрозы: ПОВЫШЕННЫЙ» использует длины массивов (`page.tsx:68-95`).

### Техническая реализация
- **API:** `GET /api/dashboard`. Тело запроса отсутствует. Параметров/query нет.
- **Структура ответа:**
  - `kpis: [{key,label,value,delta,icon[,format]}]` — 8 элементов; `delta` — захардкоженные числа (12.4, 8.1, …), не вычисляются (`dashboard.py:31-38`).
  - `charts: {threat_trend:[{date,cases,high_risk}], fraud_categories:[{category,count}], risk_distribution:[{band,count}], daily_activity:[{date,videos}]}`.
  - `widgets: {critical_alerts:[card], recent_cases:[card], emerging_threats:[{id,name,category,risk,reach}], top_risk_accounts:[{id,username,platform,avg_risk,followers}]}`; `card` = `{id,title,risk_score,category,severity,platform,views,status,created_at}` (`_case_card`, `:129-141`).
- **Валидации (Pydantic):** отсутствуют — ответ формируется как обычный dict, без `response_model`. [ФАКТ]
- **Бизнес-правила:** пороги high_risk≥70, critical=severity, active∈{open,in_review,escalated}, suspicious avg_risk≥60, банды риска 85/70/45.
- **Таблицы/модели:** `Video` (`models.py:64`), `Case` (`:97`), `Account` (`:24`), `Campaign` (`:45`), `Entity` (`:153`).
- **Очереди (Celery):** не использует. **События (ActivityEvent/audit):** не пишет (read-only); глобальный `AuditMiddleware` может логировать запрос (`main.py`), но сам эндпоинт событий не создаёт. **Интеграции:** нет (ни OpenAI, ни Neo4j).

### Sequence Diagram
```
Пользователь -> Браузер(/): открыть Командный центр
Браузер -> page.tsx(useApi): GET /backend/api/dashboard
page.tsx -> Next rewrite: /backend/api/* -> backend /api/*
Next -> FastAPI: GET /api/dashboard
FastAPI -> dashboard(): Depends(get_db)
dashboard() -> Postgres: count Video; SELECT * Case; count Campaign/Account/Entity; SUM views; SELECT * Video; top Account/Campaign; get Video по case
Postgres -> dashboard(): строки
dashboard() -> FastAPI: {kpis, charts, widgets}
FastAPI -> page.tsx: JSON
page.tsx -> Пользователь: KPI-карты, графики, виджеты
```

### Состояния
- **Начальное:** `loading=true`, скелетоны (`page.tsx:101-102`).
- **Промежуточные:** fetch в полёте; при ошибке `error` (баннер `ErrorState`, `page.tsx:97`).
- **Конечное:** `data` заполнена — отрисованы KPI/графики/виджеты; либо устойчивое состояние ошибки.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| Сетевой/прокси сбой, `res.ok=false` | backend недоступен, 5xx, rewrite не настроен | `apiGet` бросает `Error("API /dashboard failed: <status>")` (`api.ts:30-31`) → `ErrorState` | Поднять backend, проверить `BACKEND_INTERNAL_URL` |
| 500 на backend | `_case_card`: кейс ссылается на отсутствующее видео — `db.get` вернёт None, но код это обрабатывает (`video.title if video else ""`, `:133`); реальный 500 — при сбое БД | FastAPI 500, фронт показывает ошибку | Проверить целостность FK, доступность Postgres |
| Пустая БД | нет кейсов/видео | 200 с нулевыми KPI, `threat_trend=[]` (`:61-62`) | Не ошибка; запустить ингест/seed |
| Падение `min/max` по датам | защищено `if cases:` (`:49`) | Безопасно → `[]` | — |

### Права доступа
- [ФАКТ] Auth-зависимости нет: эндпоинт открыт всем. При `AUTH_ENABLED=false` (дефолт) запрос идёт как синтетический admin (`security/auth.py:33-40`), но это не влияет, т.к. проверки роли отсутствуют.
- [ПРЕДПОЛОЖЕНИЕ] При `AUTH_ENABLED=true` эндпоинт остаётся публичным (нет `Depends(require_role)`), что может быть нежелательно для роли viewer-ограничений — это потенциальный пробел контроля доступа.

### Edge Cases
- **Пустые данные:** `n` не используется (только в analytics); тут пустые массивы и нули — UI рисует пустые графики/«Критических оповещений нет» (`page.tsx:213`). [ФАКТ]
- **Некорректные данные:** `category=None` попадёт ключом в `Counter` (`:65`) → в графике пустой лейбл. [ПРЕДПОЛОЖЕНИЕ]
- **Конкурентность:** read-only, идемпотентен; возможны слегка несогласованные срезы между несколькими `query` (нет единой транзакции-снапшота). [ПРЕДПОЛОЖЕНИЕ]
- **Производительность:** два полных `Case.all()`/`Video.all()` + N запросов `db.get(Video)` в `_case_card` — N+1 на больших объёмах. [ФАКТ/ПРЕДПОЛОЖЕНИЕ о деградации]
- **Capability-gating:** не зависит от ключей/модулей — всегда детерминированно работает на данных БД. `delta` в KPI всегда фиктивны (захардкожены), это не реальная динамика. [ФАКТ]

### Пример
БД: 50 видео, 18 кейсов (5 с risk≥70, 2 critical, 9 active), 3 кампании, 40 аккаунтов (7 с avg_risk≥60), 120 сущностей, сумма views = 4 820 000. Ответ: `kpis` videos=50/high_risk=5/critical=2/active=9/networks=3/accounts=7/entities=120/reach=4820000 (UI: «4.8M»); `risk_distribution` напр. `[{Критический,2},{Высокий,3},{Средний,8},{Низкий,5}]`; `widgets.critical_alerts` — 2 карточки. Баннер: «Критических оповещений: 2 · Активных сетей: 3».

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Открыть `/` | `useApi("/dashboard")`, скелетоны | Загрузка |
| 2 | — | `GET /api/dashboard`, агрегация по 5 таблицам | JSON kpis/charts/widgets |
| 3 | Смотрит дашборд | Рендер KPI, 4 графиков, 4 виджетов | Сводка угроз |
| 4 | Клик по карточке | Переход `/cases/{id}` и т.п. | Навигация в кейс |

---

# Функционал 2 — Эндпоинт `GET /api/analytics`

### Общая информация
- **Название:** Аналитика обнаружения.
- **Назначение:** Вернуть метрики качества детекции: средний вклад каналов модели, воронку триажа, разбивку вердиктов, матрицу категория×серьёзность, пропускную способность источников, scatter «риск vs уверенность» и сводные KPI.
- **Для кого:** Аналитики/руководители (admin/analyst/viewer).
- **Где расположен:** `backend/app/routers/analytics.py:16-76`. Потребитель — `frontend/app/analytics/page.tsx:57`.

### Бизнес-логика
- [ФАКТ] Отвечает на вопросы «какие сигналы тянут риск», «как кейсы проходят от ингеста до эскалации», «сколько проверено», «как соотносятся риск и уверенность». Каналы: Speech/OCR/Visual/Metadata/Network (`analytics.py:22-28`).
- Поддерживает процессы калибровки модели, контроля нагрузки источников и SLA ревью (`review_rate`, `:73`).

### Пошаговый сценарий
1. **Пользователь** открывает `/analytics`.
   - **Интерфейс:** заголовок «Аналитика обнаружения» (`analytics/page.tsx:63-66`); 4 `StatPill`, графики (radar, воронка bar, donut вердиктов, stacked bar категория×серьёзность, scatter, bar throughput).
   - **Frontend:** `useApi<any>("/analytics")` (`:57`); при `error` сразу `ErrorState` и ранний return (`:59`); иначе скелетоны.
2. **Frontend** делает `GET /backend/api/analytics`.
3. **Backend** загружает `cases = db.query(Case).all()`, `n = len(cases) or 1` (защита от деления на ноль) (`analytics.py:18-19`).
4. **Backend** считает `channel_avg` — среднее `risk_speech/ocr/visual/metadata/network` по всем кейсам, округление до 1 знака (`:22-29`).
5. **Backend** строит `verdict_funnel`: Ingested=count(Video), Cases=len, High risk (≥70), Reviewed (verdict≠"unreviewed"), Confirmed, Escalated (`:32-40`).
6. **Backend** строит `category_severity` — `defaultdict(Counter)` по `category`→`severity` (`:43-49`); `source_throughput` из `Source` (collected desc) (`:52-55`); `scatter` первых 120 кейсов `{risk,confidence,category}` (`:58-61`).
7. **Backend** считает KPI: `avg_risk`, `avg_confidence`, `review_rate` (% проверенных), `ingest_events` = count(ActivityEvent где kind=="ingest") (`:70-75`).
8. **Frontend** рисует: `RiskRadar(channel_avg)`, вертикальный bar воронки, donut `verdict_breakdown` с цветами по вердикту (`page.tsx:126-131`), stacked bar по 4 severity, scatter, bar throughput (collected+flagged). RU-перевод через `cat/sev/verdict` (`page.tsx:24,137,158`).

### Техническая реализация
- **API:** `GET /api/analytics`. Тело отсутствует, параметров нет.
- **Структура ответа:** `{channel_avg:[{channel,value}], verdict_funnel:[{stage,count}], verdict_breakdown:[{verdict,count}], category_severity:[{category, critical?, high?, medium?, low?}], source_throughput:[{platform,name,collected,flagged}], scatter:[{risk,confidence,category}], kpis:{avg_risk,avg_confidence,review_rate,ingest_events}}`.
- **Валидации:** нет `response_model`; `n = len(cases) or 1` предотвращает ZeroDivision (`:19`). [ФАКТ]
- **Бизнес-правила:** «Reviewed» = любой вердикт, кроме `unreviewed`; «High risk» порог 70; scatter обрезан до 120 точек.
- **Таблицы/модели:** `Case` (`models.py:97`, поля risk_*, analyst_verdict, confidence), `Video` (`:64`), `Source` (`:192`), `ActivityEvent` (`:209`, фильтр `kind=="ingest"`).
- **Очереди/события/интеграции:** нет; read-only.

### Sequence Diagram
```
Пользователь -> /analytics: открыть
page.tsx -> useApi: GET /backend/api/analytics
Next -> FastAPI: GET /api/analytics
FastAPI -> analytics(): Depends(get_db)
analytics() -> Postgres: SELECT * Case; count Video; SELECT Source; count ActivityEvent(kind=ingest)
Postgres -> analytics(): строки
analytics() -> page.tsx: {channel_avg, funnel, breakdown, matrix, throughput, scatter, kpis}
page.tsx -> Пользователь: radar/funnel/donut/stacked/scatter/throughput
```

### Состояния
- **Начальное:** `loading=true`, скелетоны.
- **Промежуточные:** fetch; ошибка → ранний `ErrorState` (`page.tsx:59`).
- **Конечное:** графики отрисованы.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| `API /analytics failed: <status>` | backend недоступен/5xx | `useApi.error` → `ErrorState`, контента нет | Поднять backend |
| Пустая БД | нет кейсов | `n=1`, все средние = 0, `review_rate=0` (`:71-73`) | Не ошибка; ингест данных |
| `category`/`verdict`=None | данные без значения | Ключ None в `Counter`; donut/stacked может дать пустой сегмент | Нормализовать данные при ингесте |
| 500 | сбой Postgres | FastAPI 500 → фронт ошибка | Диагностика БД |

### Права доступа
- [ФАКТ] Auth-зависимости нет — публичный (см. общий блок). При выключенной авторизации — синтетический admin. То же предположение о пробеле при `AUTH_ENABLED=true`.

### Edge Cases
- **Пустые данные:** защищено `or 1`; UI рисует нулевые графики. [ФАКТ]
- **scatter>120:** отрезается до 120 — на больших объёмах диаграмма неполная (`:60`). [ФАКТ]
- **Источники без данных:** `source_throughput=[]` → пустой bar. [ФАКТ]
- **Конкурентность:** read-only; возможна рассинхронизация срезов между `query`. [ПРЕДПОЛОЖЕНИЕ]
- **Capability-gating:** не зависит от ключей; `channel_avg` отражает то, что записали аналитические этапы (если ASR/OCR/визуал в фолбэке, их `risk_*` могут быть детерминированными/нулевыми — здесь просто усредняются). [ПРЕДПОЛОЖЕНИЕ]

### Пример
18 кейсов: средние risk_speech=61.2/ocr=44.0/visual=30.5/metadata=22.1/network=51.7 → `channel_avg`. `verdict_funnel`: Ingested 50 → Cases 18 → High risk 5 → Reviewed 11 → Confirmed 4 → Escalated 2. `kpis`: avg_risk 58.3, avg_confidence 72%, review_rate 61.1%, ingest_events 134. UI: радар с пиком на Speech, воронка сужается к Escalated.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Открыть `/analytics` | `useApi("/analytics")` | Скелетоны |
| 2 | — | Агрегация Case/Video/Source/ActivityEvent | JSON метрик |
| 3 | Анализирует графики | Рендер radar/funnel/scatter/… | Картина качества детекции |

---

# Функционал 3 — Эндпоинт `GET /api/stream` (SSE, живой поток)

### Общая информация
- **Название:** Server-Sent Events поток активности (живая лента угроз).
- **Назначение:** Стримить новые `ActivityEvent` в реальном времени (ингест/ревью/алерты) для виджета в командном центре; также демонстрируемо через `curl -N /api/stream` (`stream.py:1-4`).
- **Для кого:** Любой пользователь дашборда.
- **Где расположен:** `backend/app/routers/stream.py:20-59` (`_event_source` генератор + `stream()` эндпоинт). Потребитель — `frontend/components/live-ticker.tsx`, смонтирован на `/` (`page.tsx:65`).

### Бизнес-логика
- [ФАКТ] Даёт операторам ощущение «живой» системы: показывает поток событий по мере их появления, с возможностью кликнуть в связанный кейс. Поддерживает мониторинг конвейера сбора/ревью без ручного обновления страницы.

### Пошаговый сценарий
1. **Пользователь** открывает `/`; монтируется `LiveTicker` (`live-ticker.tsx:26`).
   - **Frontend:** `useEffect` → `connect()` создаёт `new EventSource("/backend/api/stream")` (`:39`); индикатор «Переподключение…», список пуст — «Ожидание событий…» (`:118-127`).
2. **Backend** на запрос вызывает `stream()` → `StreamingResponse(_event_source(), media_type="text/event-stream")` с заголовками `Cache-Control: no-cache`, `Connection: keep-alive`, `X-Accel-Buffering: no` (`stream.py:49-59`).
3. **Backend** в `_event_source` открывает собственную сессию `SessionLocal()` (не через `get_db`) (`:21`), берёт максимальный `ActivityEvent.id` как `last_id` (`:23-24`) и отправляет первый кадр `event: hello\ndata: {"last_id": N}` (`:25`).
   - **Frontend:** `es.onopen` → `setConnected(true)` (`:42-44`); кадр `hello` имеет тип события `hello`, поэтому обработчик `onmessage` (только дефолтные `message`) его игнорирует — он не попадает в ленту. [ФАКТ]
4. **Backend** цикл `while elapsed < max_seconds(=300)`: каждые `poll=2.0` сек спит, затем выбирает `ActivityEvent.id > last_id` по возрастанию (`:27-35`).
   - Для каждой новой записи шлёт `data: {id,kind,actor,case_id,message,created_at}` и двигает `last_id` (`:36-42`).
   - Если новых нет — шлёт комментарий-heartbeat `: keep-alive` (`:43-44`).
5. **Frontend** `es.onmessage`: парсит JSON, присваивает локальный `_id` (счётчик `counterRef`), добавляет в начало списка, обрезает до `MAX_EVENTS=12` (`:46-57,17`). Рендерит карточку: бейдж `kind`, `message`, `actor · время · кейс N`; если есть `case_id` — оборачивает в `Link href="/cases/{case_id}"` (`:129-174`).
6. **По истечении 300 c** backend закрывает сессию в `finally` и завершает поток (`:45-46`). EventSource видит закрытие → `onerror` → `setConnected(false)`, `es.close()`, переподключение через 4000 мс (`:59-70`).
7. **При размонтировании** компонента `closed=true`, чистится таймер, `es.close()` (`:80-88`).

### Техническая реализация
- **API:** `GET /api/stream`, `media_type=text/event-stream`. Тело запроса отсутствует. Ответ — бесконечный (до 300 c) поток SSE-кадров.
- **Формат кадров:** `event: hello\ndata: {"last_id":N}\n\n`; затем `data: {...}\n\n` на каждое событие; `: keep-alive\n\n` как heartbeat.
- **Полезная нагрузка события:** `{id:int, kind:str, actor:str, case_id:str|null, message:str, created_at:ISO}` (`stream.py:38-41`).
- **Валидации (Pydantic):** нет; сериализация вручную через `json.dumps`. [ФАКТ]
- **Бизнес-правила/тайминги:** poll 2 c, lifetime 300 c, источник — только события с `id > last_id` (строго инкрементальная доставка по autoincrement id).
- **Таблицы/модели:** `ActivityEvent` (`models.py:209-218`), читается через отдельную `SessionLocal()`.
- **Очереди (Celery):** напрямую не использует, но события, которые он стримит, частично создаются фоновыми/прочими процессами. Продюсеры `ActivityEvent(...)`: `app/ingestion.py`, `routers/review.py`, `routers/manual.py`, `routers/workflow.py`, `routers/rules.py`, `routers/comments.py`, `routers/intel_ops.py`, `routers/media.py`, `seed.py` (grep). Celery-инфраструктура присутствует (`app/celery_app.py`, `app/tasks.py`, `tasks_digest.py`). [ФАКТ]
- **События/audit:** сам эндпоинт ничего не пишет (только читает). **Интеграции:** нет OpenAI/Neo4j.

### Sequence Diagram
```
Пользователь -> /(LiveTicker): монтирование
LiveTicker -> EventSource: open /backend/api/stream
Next -> FastAPI: GET /api/stream
FastAPI -> _event_source(): StreamingResponse
_event_source -> Postgres(SessionLocal): max(ActivityEvent.id)=last_id
_event_source -> LiveTicker: event:hello {last_id}
loop каждые 2с (<=300с):
  _event_source -> Postgres: SELECT id>last_id ORDER BY id
  Postgres -> _event_source: новые события
  _event_source -> LiveTicker: data:{event}  (или ": keep-alive")
  LiveTicker -> Пользователь: новая карточка вверху (max 12)
end / timeout 300с
_event_source -> Postgres: close()
EventSource -> onerror -> reconnect через 4с
```

### Состояния
- **Начальное:** `connected=false`, `events=[]`, «Ожидание событий…» / «Переподключение…».
- **Промежуточные:** `connected=true` после `onopen`; лента наполняется (до 12).
- **Конечное:** поток жив до 300 c, затем закрытие → авто-reconnect; при unmount — закрыт окончательно. Устойчивого «завершённого» состояния нет — это циклический долгоживущий поток.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| Разрыв соединения | сеть/прокси/таймаут 300c/закрытие backend | `es.onerror` → `setConnected(false)`, `close()`, reconnect через 4с (`:59-70`) | Автоматически; проверить сеть/прокси, если повторяется |
| Невалидный JSON в кадре | повреждённый payload | `JSON.parse` в `try/catch` → кадр пропускается (`:49-53`) | Не критично |
| Прокси-буферизация SSE | nginx/прокси буферизует | mitigated `X-Accel-Buffering: no` + `no-cache` (`stream.py:55-57`) | Настроить прокси на отключение буфера |
| Backend 5xx при старте | сбой БД в `_event_source` | поток не откроется → `onerror` → reconnect | Проверить Postgres/`SessionLocal` |
| Накопление коннектов | каждый коннект — отдельная `SessionLocal`, опрос раз в 2с | `finally: db.close()` гарантирует освобождение по завершении (`:45-46`) | При высокой нагрузке — рассмотреть pub/sub вместо polling |

### Права доступа
- [ФАКТ] Auth-зависимости нет вообще (даже `get_db` не используется) — поток публичен. При `AUTH_ENABLED=false` это согласуется с дев-режимом; при `AUTH_ENABLED=true` EventSource не передаёт `Authorization` (браузерный API без кастомных заголовков), и backend его и не требует — то есть лента остаётся открытой. [ФАКТ/ПРЕДПОЛОЖЕНИЕ о пробеле]

### Edge Cases
- **Пустые данные:** новых событий нет → только heartbeat; UI остаётся «Ожидание событий…» (events пуст). [ФАКТ]
- **Пропуск кадра `hello`:** содержит `last_id`, но не отображается, т.к. фронт слушает только дефолтный `message`, а кадр помечен `event: hello` (`stream.py:25` vs `live-ticker.tsx:46`). Это потенциальная мелкая нестыковка — `last_id` от backend фронтом не используется. [ФАКТ]
- **Дубликаты:** доставка строго `id > last_id`, дублей в рамках одного коннекта нет; но после reconnect backend заново берёт текущий max id — события, созданные во время разрыва, не «доберутся» задним числом (фронт увидит только новые после переподключения). [ФАКТ — потеря событий в окне разрыва]
- **Конкурентность:** несколько вкладок = несколько независимых потоков/сессий; нагрузка линейно растёт (по 1 запросу/2с на коннект). [ПРЕДПОЛОЖЕНИЕ о масштабировании]
- **Порядок:** фронт вставляет новое в начало и режет до 12 (`slice(0,12)`), старые вытесняются (`:56`). [ФАКТ]
- **Capability-gating:** не зависит от внешних ключей; лента «живая» ровно настолько, насколько другие модули генерируют `ActivityEvent`. Без активного ингеста поток показывает только heartbeat. [ФАКТ/ПРЕДПОЛОЖЕНИЕ]

### Пример
Оператор открывает `/`. Backend шлёт `hello {last_id: 134}`. Через 2с воркфлоу ревью пишет `ActivityEvent(id=135, kind="review", actor="a.aitmaganbetov", case_id="CASE-2041", message="Кейс эскалирован")`. Следующий poll отдаёт `data:{...135...}` → в ленте появляется карточка с бейджем `REVIEW`, текстом «Кейс эскалирован», подписью «a.aitmaganbetov · 14:21 · кейс CASE-2041», клик ведёт на `/cases/CASE-2041`. Если 2с событий нет — приходит `: keep-alive`, лента не меняется. На 300-й секунде поток закрывается, через 4с EventSource переподключается, индикатор кратко «Переподключение…» → «Подключено».

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Открыть `/` | `EventSource("/backend/api/stream")`, `hello` | «Подключено», лента пуста |
| 2 | Ждёт | poll каждые 2с, `id>last_id` | Новые карточки сверху (≤12) |
| 3 | Клик по событию с case_id | `Link → /cases/{id}` | Переход в кейс |
| 4 | Простой | 300с lifetime, затем reconnect | Бесшовное продолжение |

---

# Функционал 4 — Страница «Командный центр» (`frontend/app/page.tsx`)

### Общая информация
- **Название / Назначение / Роль / Расположение:** Главная страница-агрегатор; визуализирует ответ `/dashboard` + встраивает `LiveTicker`; для всех ролей; `frontend/app/page.tsx:49-290`.

### Бизнес-логика
- [ФАКТ] Единая точка входа оператора: статус-бейдж realtime, живая лента, глобальный баннер угрозы, 8 KPI, 4 графика, 4 виджета с навигацией в кейсы/кампании/аккаунты.

### Пошаговый сценарий
1. Маунт → `useApi("/dashboard")` (см. Функционал 1) + `LiveTicker` коннектится к SSE.
2. `loading` → скелетоны; `error` → `ErrorState` (`:97`).
3. `data` → баннер строится из `critical_alerts.length`/`emerging_threats.length` (`:80-90`), KPI с RU-лейблами, графики и виджеты-ссылки.

### Техническая реализация
- **Frontend-only;** API: `GET /dashboard`. Компоненты: `KpiCard`, `RiskPill`, `CaseListItem` (`widgets.tsx`), `ThreatTrendChart`/`RiskDonut`/`CategoryBarChart`/`ActivityBars` (`charts.tsx`), `LiveTicker`. Хелперы `compactNumber`, i18n `cat/sev` (`page.tsx:17,20`).
- **Состояния/Ошибки/Права/Edge:** наследуются от `/dashboard` и `LiveTicker` (см. выше). Доп. edge: пустой `critical_alerts` → «Критических оповещений нет» (`:213`).

### Sequence Diagram
```
Пользователь -> page.tsx: маунт
page.tsx -> LiveTicker(SSE) + useApi(/dashboard)
useApi -> backend -> data -> KPI/графики/виджеты
Пользователь -> Link(/cases|/campaigns|/accounts): навигация
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Открыть `/` | fetch /dashboard + SSE | Скелетоны → контент |
| 2 | Клик виджета | router push | Деталь-страница |

---

# Функционал 5 — Страница «Аналитика» (`frontend/app/analytics/page.tsx`)

### Общая информация
- Визуализирует ответ `/analytics`; для admin/analyst/viewer; `frontend/app/analytics/page.tsx:56-219`.

### Бизнес-логика
- [ФАКТ] Дашборд качества детекции: 4 StatPill + 6 диаграмм (radar каналов, воронка, donut вердиктов, stacked категория×серьёзность, scatter, throughput источников). RU через `cat/sev/verdict`.

### Пошаговый сценарий
1. Маунт → `useApi("/analytics")` (`:57`). 2. `error` → ранний `ErrorState` (`:59`). 3. `loading` → скелетоны. 4. `data` → отрисовка через recharts (`RiskRadar`, `BarChart`, `PieChart`, `ScatterChart`).

### Техническая реализация
- API: `GET /analytics`. Цвета: `VERDICT_COLORS`/`SEV_COLORS`/`CAT_COLORS` (`:27-39`). Кастомный `TipBox` (`:41-54`). Stacked bar по `["critical","high","medium","low"]` (`:161-163`).

### Состояния/Ошибки/Права/Edge
- Наследуются от `/analytics`. Edge: при `error` страница рендерит только `ErrorState`, без частичного контента (ранний return — отличие от dashboard).

### Sequence Diagram
```
Пользователь -> analytics/page.tsx: маунт
page.tsx -> useApi(/analytics) -> backend -> data
page.tsx -> recharts: radar/funnel/donut/stacked/scatter/throughput
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Открыть `/analytics` | fetch /analytics | Скелетоны → графики |
| 2 | Навести на график | `TipBox` тултип | Детализация значения |

---

# Функционал 6 — Компонент `LiveTicker` (`frontend/components/live-ticker.tsx`)

Полный разбор интегрирован в Функционал 3 (это клиентский потребитель `/stream`). Ключевое: управление `EventSource`, авто-reconnect (4с), `MAX_EVENTS=12`, локальный `_id`-счётчик, время через `toLocaleTimeString("ru-RU")`, клик-навигация при наличии `case_id`. Состояния `connected`/`events`; ошибки — `onerror`→reconnect; права — публичный SSE; edge — пропуск `hello`, потеря событий в окне разрыва, парс-фейл пропускается.

---

# Функционал 7 — Графики и виджеты (`charts.tsx`, `widgets.tsx`)

### Общая информация
- **Назначение:** Чистые презентационные компоненты recharts/motion без собственных запросов. `charts.tsx`: `ThreatTrendChart`, `CategoryBarChart`, `RiskDonut`, `ActivityBars`, `MiniLine`, `RiskRadar`. `widgets.tsx`: `KpiCard`, `RiskPill`, `CaseListItem`, `StatPill`.
- **Для кого:** инфраструктура UI домена.

### Бизнес-логика / Техническая реализация
- [ФАКТ] `KpiCard` (`widgets.tsx:32-62`): иконка по `kpi.icon` (карта `ICONS`), знак `delta` (up/down цвет), формат `compact`/`full`. `RiskPill` (`:64-75`): цвет по `riskColor(score)`. `CaseListItem` (`:77-95`): ссылка на `/cases/{id}`, `relativeTime`. `StatPill` (`:97-104`): лейбл+значение.
- `charts.tsx`: общий `TooltipBox` (`:27-40`), палитры `CATEGORY_COLORS`/`GRID`/`AXIS`; данные приходят пропсами от страниц.
- **Состояния:** нет внутреннего стейта (чистые функции рендера). **Ошибки:** при `undefined`-данных recharts рисует пустой контейнер; родитель управляет скелетонами. **Права:** н/п. **Edge:** пустой массив → пустой график; `data.map` с фиксированными палитрами по модулю длины (циклические цвета).

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Страница передаёт `data` | recharts/motion рендер | График/карточка |
| 2 | Наведение | `TooltipBox`/`TipBox` | Тултип |

---

# Функционал 8 — Командная палитра (`frontend/components/command-palette.tsx`)

### Общая информация
- **Название:** Command Palette (быстрый переход / поиск).
- **Назначение:** Хоткей-навигация по 15 разделам и быстрый поиск расследований.
- **Для кого:** все роли.
- **Где:** `frontend/components/command-palette.tsx:45-151`; смонтирован в `components/layout/topbar.tsx:55` (присутствует на всех страницах, включая командный центр).

### Бизнес-логика
- [ФАКТ] Ускоряет работу оператора: открытие по `⌘K/Ctrl+K`, фильтрация пунктов меню по подстроке, fallback-поиск по investigations.

### Пошаговый сценарий
1. **Пользователь** жмёт `⌘K`/`Ctrl+K` → `keydown` toggle `open` (`:51-55`); `Esc` закрывает (`:56`); либо кликает кнопку «Search… ⌘K» (`:85-92`).
2. **Интерфейс:** модал с инпутом и списком `DESTINATIONS` (`:27-43`), отфильтрованным `q` (`:66`).
3. **Пользователь** вводит текст → `filtered` обновляется; если совпадений нет и есть текст — показывается «Search investigations for "q"» (`looksLikeQuery`, `:67,134-143`).
4. **Submit/Enter** (`submit`, `:74-81`): если есть совпадения — переход на первый (`go(filtered[0].href)`); иначе — `router.push("/investigations?q=<encoded>")`.
5. Клик по пункту → `go(href)`: закрыть + `router.push` (`:69-72`).

### Техническая реализация
- **Frontend-only**, бэкенд-вызовов нет. Состояния `open`, `q`. Навигация через `next/navigation` `useRouter`. Список разделов захардкожен (`:27-43`); поиск ведёт на `/investigations?q=...` (не на endpoint этого домена). `useEffect` чистит `q` при закрытии (`:62-64`) и снимает слушатель клавиш (`:58-59`).

### Sequence Diagram
```
Пользователь -> keydown ⌘K: toggle open
Палитра -> input(q): фильтр DESTINATIONS
Пользователь -> Enter/клик: go(href) | router.push(/investigations?q=)
Router -> страница назначения
```

### Состояния
- **Начальное:** `open=false`. **Промежуточное:** `open=true`, `q` вводится, список фильтруется. **Конечное:** навигация + `open=false`, `q` сброшен.

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Нет совпадений в меню | текст не матчит лейблы | Показ опции поиска investigations (`:134`) | Уточнить запрос |
| Пустой submit | `q` пуст и совпадений нет | Ничего не происходит (условие `else if q.trim()`, `:77`) | Ввести текст |
| Конфликт хоткея с браузером | — | `e.preventDefault()` на ⌘K (`:53`) | — |

### Права доступа
- [ФАКТ] Чисто клиентский; роль не проверяется. Целевые страницы сами решают доступ. При AUTH off — все разделы открыты.

### Edge Cases
- **Пустой ввод:** список = все 15 разделов. **Регистр:** `toLowerCase` с обеих сторон (`:66`). **Спецсимволы в поиске:** `encodeURIComponent` (`:79`). **Двойной submit-хак:** `submit(new Event(...))` приведённый к `FormEvent` (`:136`) — синтетический вызов, работает т.к. `preventDefault` существует у Event. [ФАКТ]

### Пример
Оператор на `/` жмёт `Ctrl+K`, печатает «ana» → видит «Analytics» → Enter → `/analytics`. Печатает «wallet 0xABC» (нет совпадений в меню) → Enter → `/investigations?q=wallet%200xABC`.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | `⌘K` | toggle `open` | Открыт модал |
| 2 | Ввод текста | фильтр `DESTINATIONS` | Список сужается |
| 3 | Enter | `go(first)` или push investigations | Навигация |

---

## Сводные замечания по домену (кросс-функциональные)
- [ФАКТ] Весь домен — read-only/презентационный; не создаёт `ActivityEvent`, не использует Celery/OpenAI/Neo4j напрямую. SSE лишь читает события, произведённые другими доменами.
- [ФАКТ] Отсутствие auth-зависимостей на всех трёх эндпоинтах — единый паттерн; в дев-режиме (`AUTH_ENABLED=false`, `config.py:28`) это ожидаемо (синтетический admin, `security/auth.py:33-40`), но в проде эндпоинты остаются публичными без `require_role` — отметить как зону внимания по контролю доступа.
- [ФАКТ] `delta`-значения KPI на `/dashboard` захардкожены (`dashboard.py:31-38`) и не отражают реальную динамику — это «витринные» числа.
- [ПРЕДПОЛОЖЕНИЕ] Потенциальные узкие места производительности: N+1 в `_case_card` и двойные `*.all()` на `/dashboard`; один SQL-poll каждые 2с на каждый открытый SSE-коннект в `/stream`.

Релевантные файлы: `/var/www/ai-media-watch/backend/app/routers/dashboard.py`, `/var/www/ai-media-watch/backend/app/routers/analytics.py`, `/var/www/ai-media-watch/backend/app/routers/stream.py`, `/var/www/ai-media-watch/backend/app/models.py`, `/var/www/ai-media-watch/backend/app/main.py`, `/var/www/ai-media-watch/backend/app/security/auth.py`, `/var/www/ai-media-watch/backend/app/config.py`, `/var/www/ai-media-watch/frontend/app/page.tsx`, `/var/www/ai-media-watch/frontend/app/analytics/page.tsx`, `/var/www/ai-media-watch/frontend/components/live-ticker.tsx`, `/var/www/ai-media-watch/frontend/components/widgets.tsx`, `/var/www/ai-media-watch/frontend/components/charts.tsx`, `/var/www/ai-media-watch/frontend/components/command-palette.tsx`, `/var/www/ai-media-watch/frontend/lib/api.ts`, `/var/www/ai-media-watch/frontend/components/layout/topbar.tsx`, `/var/www/ai-media-watch/frontend/next.config.*`.


---

## Домен: Администрирование, система, конфигурация, наблюдаемость

Этот домен охватывает служебные endpoint'ы управления данными (seed/stats/sync-graph), наблюдаемость и состояние инфраструктуры (health/llm-usage/capabilities/metrics), а также рантайм-конфигурацию платформы (config get/post). Frontend представлен двумя страницами: `frontend/app/settings/page.tsx` (Система и настройки) и `frontend/app/ops/page.tsx` (Операции и обмен данными).

**Сквозные [ФАКТ], важные для всего домена:**

- Роутеры `admin` и `system` подключаются с префиксом `/api` (`backend/app/main.py:234,241,244`), то есть фактические пути — `/api/admin/*`, `/api/system/*`. Endpoint `/metrics` монтируется БЕЗ префикса (`backend/app/observability.py:325`).
- **Ни один** endpoint в `admin.py` и `system.py` не объявляет зависимость `Depends(require_role(...))` или `Depends(get_current_user)` (кроме `get_db`). [ФАКТ: `backend/app/routers/admin.py:19-37`, `backend/app/routers/system.py:28-109`]. Механизм ролей `require_role` существует (`backend/app/security/auth.py:257-271`), но к этим маршрутам он НЕ применён. Значит, даже при `AUTH_ENABLED=true` админ- и системные endpoint'ы остаются открытыми на уровне маршрутизатора. [ПРЕДПОЛОЖЕНИЕ: это уязвимость/недоработка — деструктивный `POST /admin/reseed` доступен без аутентификации; реальная защита возможна лишь на уровне reverse-proxy/сети.]
- В dev-режиме `AUTH_ENABLED=false` (дефолт, `backend/app/config.py:auth_enabled=False`) `get_current_user` возвращает синтетического admin (`backend/app/security/auth.py:33-40,237`).
- Мутирующие запросы (POST/PUT/PATCH/DELETE) логируются `AuditMiddleware` в таблицу `audit_logs` (`backend/app/security/audit.py:100-141`): actor выводится из bearer-токена либо `anonymous`, фиксируются метод, путь, IP, status_code, query. Это покрывает `POST /admin/reseed`, `POST /admin/sync-graph`, `POST /system/config`. GET-запросы не аудируются.

---

## 1. GET /admin/stats — текущие счётчики строк

### Общая информация
- **Название:** Статистика данных (row counts).
- **Назначение:** Вернуть актуальное число строк ключевых таблиц без пересборки/перезаписи. [ФАКТ: `backend/app/routers/admin.py:19-21`, докстринг 1-9]
- **Для кого:** оператор/администратор/аналитик (для проверки состояния демо-датасета). На отдельной UI-кнопки нет; вызывается напрямую/инструментами.
- **Где расположен:** `GET /api/admin/stats` → `admin_stats()` → `app.seed.stats()` (`backend/app/seed.py:533-547`).

### Бизнес-логика
Решает задачу быстрой инвентаризации данных: сколько аккаунтов, видео, кейсов, кампаний, сущностей, связей. Используется при отладке, после reseed, для smoke-проверки наполнения БД. [ФАКТ: `stats()` возвращает 7 счётчиков, `backend/app/seed.py:537-545`]

### Пошаговый сценарий
1. Клиент шлёт `GET /api/admin/stats`.
   - **Backend:** `admin_stats()` вызывает `stats()`; открывается `SessionLocal()` (`seed.py:535`).
   - **Запросы:** `db.query(Account).count()`, `Video`, `Case`, `Campaign`, `Entity`, `CaseEntity` (как `case_entity_links`), `CaseRelation` (как `case_relations`). [ФАКТ: `seed.py:537-545`]
   - **Сохранение:** нет (read-only). Сессия закрывается в `finally` (`seed.py:546-547`).
   - **Проверки/ограничения:** нет валидации; нет параметров.

### Техническая реализация
- **API:** `GET /api/admin/stats`.
- **Тело запроса:** отсутствует.
- **Структура ответа:** `{accounts:int, videos:int, cases:int, campaigns:int, entities:int, case_entity_links:int, case_relations:int}`. [ФАКТ: `seed.py:537-545`]
- **Валидации (Pydantic):** нет (нет тела/параметров).
- **БД/модели:** `Account, Video, Case, Campaign, Entity, CaseEntity, CaseRelation`.
- **Очереди/события/интеграции:** нет.

### Sequence Diagram
```
Оператор -> (HTTP клиент) -> FastAPI admin_stats -> seed.stats() -> SessionLocal -> Postgres (7 COUNT) -> JSON-счётчики -> Оператор
```

### Состояния
- Начальное: БД в произвольном состоянии (пустая/наполненная).
- Промежуточное: открыта read-only сессия, выполняются COUNT.
- Конечное: JSON со счётчиками; сессия закрыта.

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления (HTTP) |
|---|---|---|---|
| 500 Internal Server Error | Postgres недоступен / таблицы не созданы | Исключение из `.count()` пробрасывается (нет try/except в `stats()`) | Проверить health, запустить миграции/seed → 500 |
| Пустые счётчики (нули) | БД не сидирована | Возвращает нули (не ошибка) | Вызвать `POST /admin/reseed` |

### Права доступа
Маршрутизатор не накладывает роли [ФАКТ: `admin.py:19-21`]. В dev — синтетический admin. Чтение безопасно, но эндпоинт открыт всем имеющим сетевой доступ. [ПРЕДПОЛОЖЕНИЕ]

### Edge Cases
- Пустая БД → нули.
- Потеря соединения с Postgres → 500.
- Конкурентность: счётчики могут не быть консистентны между собой при параллельном reseed (выполняются как отдельные COUNT). [ПРЕДПОЛОЖЕНИЕ]
- Capability-gating: не зависит от ключей/модулей.

### Пример
Запрос `GET /api/admin/stats` после стартового seed → `{"accounts":25,"videos":100,"cases":60,"campaigns":5,"entities":45,"case_entity_links":<N>,"case_relations":<M>}`. (25 аккаунтов, 100 видео, 60 кейсов, 5 кампаний, пул сущностей 20+10+5+5+5=45 — `seed.py:6,114-140,191,210,249,244`.)

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | GET /admin/stats | 7× COUNT по таблицам | JSON со счётчиками |

---

## 2. POST /admin/reseed — перегенерация демо-датасета

### Общая информация
- **Название:** Reseed (wipe + regenerate).
- **Назначение:** Регенерировать детерминированный демо-датасет; при `force=true` — сначала TRUNCATE всех таблиц. [ФАКТ: `admin.py:24-27`; `seed.py:143-528`]
- **Для кого:** администратор/оператор демо-среды.
- **Где расположен:** `POST /api/admin/reseed?force=<bool>` → `admin_reseed()` → `seed(force=...)`.

### Бизнес-логика
Обеспечивает воспроизводимый стартовый набор данных (25 аккаунтов, 5 кампаний, 100 видео ≈60 мошеннических→кейсы, пул сущностей, связи, гео, алерты, комментарии). Детерминизм через `random_seed=1337` (`config.py`, `seed.py:165-167`). Используется для демонстраций, сброса состояния, тестов. Запускает реальный пайплайн анализа `analyze(...)` для каждого мошеннического видео (`seed.py:302-312`) и систему алертов `evaluate_alerts` (`seed.py:410-411`).

### Пошаговый сценарий
1. Клиент шлёт `POST /api/admin/reseed` (по умолчанию `force=True`, `admin.py:25`).
   - **Backend:** `seed(force)`; `Base.metadata.create_all(engine)` (`seed.py:144`) гарантирует наличие таблиц.
2. Проверка существующих данных.
   - Если найден хотя бы один `Case` и `force=False` → ранний выход `{"status":"exists"}` (`seed.py:147-150`).
3. При `force=True` — очистка.
   - `TRUNCATE TABLE <все sorted_tables> RESTART IDENTITY CASCADE` одним запросом (`seed.py:156-163`). Это затрагивает ВСЕ зарегистрированные таблицы, включая `risk_scores`/`case_embeddings`/`app_settings`/`audit_logs` и т.д.
4. Генерация.
   - Сущности (пул telegram/website/wallet/phone/email — `seed.py:114-140,172-187`), 25 аккаунтов (`191-206`), 5 кампаний (`210-223`), 5 источников (`227-235`), watchlist по `DEFAULT_WATCHLIST` (`238-239`), `db.flush()`.
   - 100 видео: первые 60 — scam (`is_scam = v<60`), каждому подбирается шаблон категории и подставляются сущности (`256-294`); benign — без кейса (`297-298`).
   - Для scam: `source.flagged += 1`, прогон `analyze(...)` с `network_signal` (`302-312`), создание `Case` с детерминированным статусом/вердиктом (~45% триаж, `317-369`), `db.flush()` (`375`).
   - `ActivityEvent` kind=`ingest` (+`review` если триаж) (`378-390`).
   - `CaseEntity` для каждой найденной в транскрипте сущности (`395-407`), `evaluate_alerts(..., mark_read=True)` (`410-411`).
   - Комментарии на топ-12 кейсов (`416-429`), 6 последних алертов → unread (`432-434`), пересчёт риска сущностей/аккаунтов/кампаний (`437-479`), `CaseRelation` similarity (`481-506`), системный `ActivityEvent` (`508-512`).
   - `db.commit()` (`514`).
5. Подсчёт итоговых counts и возврат `{"status":"seeded", ...}` (`515-528`).

### Техническая реализация
- **API:** `POST /api/admin/reseed?force=<bool>` (query-параметр `force`, дефолт `True`).
- **Тело запроса:** отсутствует.
- **Ответ:** `{"status":"exists"}` ИЛИ `{"status":"seeded", accounts, videos, cases, campaigns, entities, sources, activity_events, watchlists, alerts, comments}` (`seed.py:515-528`).
- **Валидации:** `force: bool` парсится FastAPI из query; невалидный bool → 422.
- **Бизнес-правила:** детерминизм (seed 1337); 60 scam→кейсы; ~70% scam-видео в кампании (`267`); ~45% кейсов триажированы (`323`).
- **БД/модели:** Entity, Account, Campaign, Source, Watchlist, Video, Case, ActivityEvent, CaseEntity, Alert, Comment, CaseRelation, AppSetting (косвенно — TRUNCATE затрагивает все).
- **Очереди (Celery):** не вызываются напрямую (синхронно в HTTP-обработчике).
- **События/audit:** создаёт `ActivityEvent` (ingest/review/system); сам POST логируется `AuditMiddleware` (`audit.py:106-126`).
- **Интеграции:** через `analyze()` (`pipeline.py`) — capability-gated провайдеры (ASR/OCR/NER/risk_model); алерты через `alerting.evaluate`.

### Sequence Diagram
```
Админ -> HTTP POST /admin/reseed?force=true -> FastAPI admin_reseed
  -> seed(force) -> create_all -> [force] TRUNCATE ... CASCADE
  -> генерация (Entity/Account/Campaign/Source/Watchlist)
  -> цикл 100 видео -> [scam] pipeline.analyze() -> Case/ActivityEvent/CaseEntity/Alert
  -> агрегаты риска + CaseRelation -> COMMIT
  -> counts -> JSON {"status":"seeded",...}
AuditMiddleware -> audit_logs (после ответа)
```

### Состояния
- Начальное: БД любая.
- Промежуточные: TRUNCATE (всё стёрто) → поэтапная вставка с flush'ами.
- Конечное: полностью наполненная детерминированная БД; commit.
- Особое: при `force=False` и наличии данных — состояние не меняется (`exists`).

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| 422 Unprocessable Entity | `force` не парсится как bool | FastAPI отклоняет | передать `true/false/1/0` |
| 500 | Сбой Postgres / FK / ошибка в `analyze` | Исключение пробрасывается; commit не выполнен (откат на уровне сессии в `finally:db.close()`, `seed.py:529-530`) | проверить health/логи; повторить |
| Частичная запись | Сбой между flush'ами без commit | Незакоммиченные данные не сохраняются (нет промежуточных commit'ов кроме TRUNCATE на `163`) | повторить reseed [ПРЕДПОЛОЖЕНИЕ] |
| Долгое выполнение / таймаут шлюза | 60 прогонов `analyze` синхронно | Возможен 504 на прокси | увеличить таймаут; запускать вне HTTP [ПРЕДПОЛОЖЕНИЕ] |

### Права доступа
Маршрут БЕЗ ролей [ФАКТ: `admin.py:24-27`]. В dev — синтетический admin. **Деструктивный** endpoint открыт без auth даже при `AUTH_ENABLED=true` (на уровне роутера). [ПРЕДПОЛОЖЕНИЕ: критичный риск, защищать сетью/прокси.]

### Edge Cases
- Пустая БД + `force=false` → `seeded` (нет данных → не `exists`).
- `force=false` + есть кейсы → `exists`, без изменений.
- TRUNCATE удаляет `app_settings` → пользовательский тумблер autocollect сбрасывается к дефолту. [ФАКТ: `seed.py:158` берёт все `sorted_tables`, AppSetting входит]
- Конкурентные reseed: два параллельных TRUNCATE+вставка → race, возможны дедлоки/частичные данные. [ПРЕДПОЛОЖЕНИЕ]
- Capability-gating: если реальные провайдеры недоступны, `analyze` использует детерминированный фолбэк — данные всё равно генерируются.

### Пример
`POST /api/admin/reseed?force=true` → TRUNCATE всех таблиц → генерация → `{"status":"seeded","accounts":25,"videos":100,"cases":60,"campaigns":5,"entities":45,"sources":5,"activity_events":<≈87>,"watchlists":<len(DEFAULT_WATCHLIST)>,"alerts":<N>,"comments":<12..24>}`. (`activity_events` = 60 ingest + число триажированных review + 1 system; comments — по 1-2 на топ-12 кейсов.)

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | POST /admin/reseed?force=true | create_all + TRUNCATE CASCADE | пустая схема |
| 2 | — | генерация + analyze + алерты + агрегаты | наполненная БД |
| 3 | — | commit + counts | JSON `seeded` + audit_log |

---

## 3. POST /admin/sync-graph — выгрузка графа расследований в Neo4j

### Общая информация
- **Название:** Sync graph to Neo4j.
- **Назначение:** Построить граф из Postgres и записать его в Neo4j (best-effort). [ФАКТ: `admin.py:30-37`]
- **Для кого:** администратор/оператор.
- **Где расположен:** `POST /api/admin/sync-graph` → `admin_sync_graph()`; использует `graph_builder.build_graph` и `neo4j_client.sync_graph`.

### Бизнес-логика
Postgres — источник истины графа; Neo4j — опциональное хранилище для графовых запросов/визуализации. Endpoint реплицирует граф (узлы: case/video/account/entity; рёбра generated/posted/…) в Neo4j. (`graph_builder.py:1-60`)

### Пошаговый сценарий
1. Клиент шлёт `POST /api/admin/sync-graph`.
   - **Backend:** `build_graph(limit=400)` строит узлы/рёбра из Postgres (берёт топ-400 кейсов по `risk_score`, `graph_builder.py:40-42`).
2. Сериализация: `n.model_dump()`, `e.model_dump()` (Pydantic GraphNode/GraphEdge) → `sync_graph(nodes, edges)` (`admin.py:35-36`).
3. В `neo4j_client.sync_graph`: проверка `is_available()` (`neo4j_client.py:64`); если недоступен → `return False`. Иначе `MATCH (n:AMW) DETACH DELETE n`, затем `CREATE` узлов и рёбер (`neo4j_client.py:67-86`).
4. Возврат `{"synced":bool, "nodes":int, "edges":int}` (`admin.py:37`).

### Техническая реализация
- **API:** `POST /api/admin/sync-graph`. Тела нет.
- **Ответ:** `{"synced": true|false, "nodes": <len>, "edges": <len>}`.
- **Валидации:** нет.
- **БД/модели:** чтение `Case, Video, Account, CaseEntity, Entity` (`graph_builder.py:9`); запись — в Neo4j (узлы `:AMW`, рёбра `:REL`).
- **Очереди:** нет; синхронно.
- **События/audit:** POST логируется в `audit_logs`.
- **Интеграции:** Neo4j через `neo4j_client` (драйвер bolt, `neo4j_client.py:24-31`).

### Sequence Diagram
```
Админ -> POST /admin/sync-graph -> FastAPI admin_sync_graph
  -> build_graph(limit=400) -> Postgres (cases/videos/accounts/entities)
  -> sync_graph(nodes,edges) -> neo4j_client.is_available()?
       да -> Neo4j: DETACH DELETE + CREATE nodes/edges -> True
       нет -> False
  -> JSON {synced,nodes,edges} -> Админ
```

### Состояния
- Начальное: Neo4j в неизвестном состоянии (содержит старый граф или недоступен).
- Промежуточное: построение графа в памяти; при доступном Neo4j — удаление старого `:AMW`.
- Конечное: Neo4j содержит свежий граф (`synced:true`) либо без изменений (`synced:false`).

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| `synced:false` (200) | Neo4j недоступен (`is_available()` ложно) | Возвращает 200 с `synced:false` (не исключение) | поднять Neo4j, повторить |
| `synced:false` (200) | Сбой внутри сессии Neo4j | `except` → `return False` (`neo4j_client.py:87-89`) | проверить логи neo4j |
| 500 | Сбой `build_graph` (Postgres) | Исключение пробрасывается | проверить Postgres |
| Частичный граф в Neo4j | Сбой посреди CREATE после DETACH DELETE | Старый граф уже удалён, новый не дописан → данные потеряны до следующего sync [ПРЕДПОЛОЖЕНИЕ: нет транзакционной обёртки на весь sync] | повторить sync |

### Права доступа
Без ролей [ФАКТ: `admin.py:30-37`]. dev — синтетический admin.

### Edge Cases
- Пустая БД → граф из 0 узлов; `sync_graph` всё равно выполнит DETACH DELETE (очистит Neo4j), вернёт `synced:true, nodes:0, edges:0`.
- Neo4j временно недоступен на старте → `synced:false`; данные в Postgres не теряются (источник истины).
- Конкурентные sync → оба делают DETACH DELETE + CREATE, возможна гонка/частичный граф. [ПРЕДПОЛОЖЕНИЕ]
- Capability-gating: Neo4j опционален; отсутствие модуля/сервиса = graceful `False`.

### Пример
`POST /api/admin/sync-graph` при поднятом Neo4j → `{"synced":true,"nodes":312,"edges":540}` (числа зависят от датасета, лимит 400 кейсов).

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | POST /admin/sync-graph | build_graph(400) из Postgres | nodes/edges в памяти |
| 2 | — | Neo4j DETACH DELETE + CREATE | граф в Neo4j |
| 3 | — | вернуть статус | `{synced,nodes,edges}` + audit |

---

## 4. GET /system/health — состояние инфраструктуры

### Общая информация
- **Название:** Health check сервисов.
- **Назначение:** Проверить доступность Postgres, Redis, Neo4j, Celery-брокера и вернуть агрегированный статус + версию. [ФАКТ: `system.py:28-52`]
- **Для кого:** оператор/администратор; UI — страница «Система и настройки».
- **Где расположен:** `GET /api/system/health`; UI `frontend/app/settings/page.tsx:41,72-108`.

### Бизнес-логика
Поддерживает наблюдаемость: одной проверкой показать, какие зависимости «живы» и с какой латентностью. Используется на странице настроек (карточки сервисов) и для дежурного мониторинга.

### Пошаговый сценарий
1. UI монтирует `SettingsPage`, `useApi("/system/health")` шлёт GET (`page.tsx:41`).
2. **Backend** `health(db)`:
   - `pg()` → `db.execute(text("SELECT 1"))` (`system.py:30-31`).
   - `redis_ping()` → `redis.from_url(redis_url, socket_connect_timeout=3).ping()` (`33-36`).
   - `neo()` → `neo4j_client.is_available()`, иначе `RuntimeError("unreachable")` (`38-42`).
   - `celery_broker` → тот же `redis_ping` (общий брокер) (`49`).
   - Каждый оборачивается `_ping()`: измеряет латентность, ловит исключения → `{status:"down", error:...[:120]}` (`19-25`).
3. `overall = "operational"` если все `up`, иначе `degraded` (`51`).
4. Ответ + `version` (`52`). UI: бейдж OVERALL_RU + 4 карточки сервисов с латентностью/статусом (`page.tsx:75-105`).

### Техническая реализация
- **API:** `GET /api/system/health`.
- **Ответ:** `{"overall":"operational"|"degraded","services":{postgres:{status,latency_ms|error}, redis:{...}, neo4j:{...}, celery_broker:{...}}, "version":"1.0.0"}` (`system.py:44-52`).
- **Валидации:** нет.
- **БД/модели:** только `SELECT 1` (через `get_db`).
- **Очереди:** Celery не пингуется напрямую — используется доступность Redis-брокера как прокси (`system.py:48-49`). [ПРЕДПОЛОЖЕНИЕ: «celery_broker up» не гарантирует живого воркера.]
- **Интеграции:** Postgres, Redis (`config.redis_url`), Neo4j (`is_available`).
- **UI-словари:** OVERALL_RU, SERVICE_META (`page.tsx:27-38`).

### Sequence Diagram
```
Оператор -> SettingsPage -> useApi GET /system/health -> FastAPI health
  -> _ping(pg: SELECT 1) -> Postgres
  -> _ping(redis ping) -> Redis
  -> _ping(neo: is_available) -> Neo4j
  -> _ping(redis ping) [celery_broker]
  -> overall + services + version -> UI карточки/бейдж
```

### Состояния
- Начальное: UI loading (Skeleton, `page.tsx:83-84`).
- Промежуточное: последовательные пинги.
- Конечное: `operational` (все up) или `degraded` (≥1 down).

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| service `down` | Зависимость недоступна | `_ping` ловит, пишет `error[:120]`, overall=`degraded`, HTTP 200 | поднять сервис |
| UI ErrorState | Сам endpoint недоступен/сеть | `useApi` error → `<ErrorState>` (`page.tsx:69`) | проверить backend |
| Медленный health | Все пинги синхронны (Redis timeout 3с, Neo4j 5с) | Ответ задержан до суммы таймаутов | проверять сеть [ПРЕДПОЛОЖЕНИЕ] |

### Права доступа
Без ролей [ФАКТ: `system.py:28-29`]. Раскрывает строки ошибок зависимостей (усечённые) — потенциальная утечка инфраструктурных деталей. [ПРЕДПОЛОЖЕНИЕ]

### Edge Cases
- Neo4j ещё стартует → `neo4j:down`, overall `degraded`, но платформа функциональна (граф строится из Postgres).
- Redis down → и `redis`, и `celery_broker` down одновременно (общий пинг).
- Потеря БД → `postgres:down`; сам `Depends(get_db)` мог бы упасть раньше при невозможности открыть сессию [ПРЕДПОЛОЖЕНИЕ].
- Capability-gating: health не зависит от ключей.

### Пример
Neo4j ещё не поднят: `{"overall":"degraded","services":{"postgres":{"status":"up","latency_ms":1.2},"redis":{"status":"up","latency_ms":0.8},"neo4j":{"status":"down","error":"unreachable"},"celery_broker":{"status":"up","latency_ms":0.7}},"version":"1.0.0"}`. UI: бейдж «Снижена производительность», карточка Neo4j красная «Недоступен».

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Открыть /settings | GET /system/health | 4 пинга |
| 2 | — | агрегация overall | бейдж + карточки латентности |

---

## 5. GET /system/llm-usage — расход токенов OpenAI

### Общая информация
- **Название:** LLM usage / бюджет токенов.
- **Назначение:** Показать израсходованные за сегодня токены OpenAI и дневной лимит. [ФАКТ: `system.py:55-68`]
- **Для кого:** администратор/FinOps.
- **Где расположен:** `GET /api/system/llm-usage`; данные из `app.llm_budget`. (На прочитанных frontend-страницах прямого вызова нет — endpoint служебный/для дашборда наблюдаемости. [ПРЕДПОЛОЖЕНИЕ])

### Бизнес-логика
Контроль затрат на LLM: предотвращает runaway-spend, показывает использованный процент бюджета. Источник — счётчик в Redis (`llm:tokens:YYYYMMDD`). Лимит из `settings.openai_daily_token_budget=5_000_000` (`config.py`).

### Пошаговый сценарий
1. GET `/api/system/llm-usage`.
   - **Backend:** `llm_budget.tokens_today()` читает `llm:tokens:<UTC-дата>` из Redis (`llm_budget.py:99-106`); если Redis нет → `0`.
   - `budget = settings.openai_daily_token_budget`.
   - Вычисляет `remaining = max(0, budget-used)`, `used_pct = used/budget*100` (или 0), `cache="redis"` если `_r()` иначе `"disabled"` (`system.py:60-68`).

### Техническая реализация
- **API:** `GET /api/system/llm-usage`.
- **Ответ:** `{"tokens_today":int,"daily_budget":int,"remaining":int,"used_pct":float,"cache":"redis"|"disabled"}`.
- **Валидации:** нет.
- **БД/модели:** нет; состояние в Redis.
- **Интеграции:** Redis (`llm_budget._r()`), счётчики обновляются в др. местах через `budget_add` (`llm_budget.py:75-83`).
- **Метрики:** связаны метрики `amw_openai_*` (`llm_budget.py:118-141`), отдаются через `/metrics`.

### Sequence Diagram
```
Админ -> GET /system/llm-usage -> FastAPI llm_usage -> llm_budget.tokens_today() -> Redis GET llm:tokens:YYYYMMDD
  -> расчёт remaining/used_pct -> JSON -> Админ
```

### Состояния
- Начальное: счётчик отсутствует/0.
- Промежуточное: чтение Redis.
- Конечное: JSON с расходом.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| `tokens_today=0`, `cache:"disabled"` | Redis недоступен | graceful: 0 и disabled, HTTP 200 (`llm_budget.py:101-106`) | поднять Redis |
| `used_pct=0` при budget=0 | Лимит = 0 | защита от деления (`system.py:66`) | задать budget |
| 500 | Неожиданный сбой импорта | редко | логи |

### Права доступа
Без ролей [ФАКТ: `system.py:55-56`]. dev — синтетический admin.

### Edge Cases
- Redis выключен → нулевой расход, `cache:"disabled"` (не вводить в заблуждение — реальный расход неизвестен). [ПРЕДПОЛОЖЕНИЕ]
- Дата по UTC (`_today` через `gmtime`, `llm_budget.py:37-39`) — смена суток в полночь UTC, не локально.
- Превышение бюджета → `remaining=0`, `used_pct>100`; реальный гейтинг вызовов делает `budget_ok()` в местах LLM-вызова, не здесь.

### Пример
После активного использования: `{"tokens_today":1234567,"daily_budget":5000000,"remaining":3765433,"used_pct":24.7,"cache":"redis"}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | GET /system/llm-usage | Redis GET счётчик | расход/лимит/остаток JSON |

---

## 6. GET /system/capabilities — режимы провайдеров (real vs fallback)

### Общая информация
- **Название:** Capability report.
- **Назначение:** Показать, какие AI-провайдеры работают «по-настоящему» (real), какие в эвристическом фолбэке (fallback) или отключены (disabled). [ФАКТ: `system.py:71-88`; `capabilities.py:58-69`]
- **Для кого:** администратор/инженер.
- **Где расположен:** `GET /api/system/capabilities`; реестр в `capabilities.py`.

### Бизнес-логика
Единый источник правды о реальном режиме платформы (capability-gating). Перед отчётом импортирует каждый провайдерский модуль, чтобы он «само-зарегистрировался» (`record(...)`). Используется для прозрачности: какие ключи/модули активированы.

### Пошаговый сценарий
1. GET `/api/system/capabilities`.
   - **Backend:** цикл по модулям: `app.providers.asr/ocr/detection/faces/ner/geo/llm`, `app.ml.risk_model`, `app.graph_intel` — `__import__(mod)` в try/except (`system.py:79-87`). Импорт триггерит `record(provider, mode, detail)` внутри каждого модуля.
   - `report()` собирает `_registry` и summary (`capabilities.py:58-69`).
2. Ответ `{providers:{...}, summary:{real,fallback,disabled,total}}`.

### Техническая реализация
- **API:** `GET /api/system/capabilities`.
- **Ответ:** `{"providers":{"<name>":{"mode":"real|fallback|disabled","detail":str},...},"summary":{"real":int,"fallback":int,"disabled":int,"total":int}}`.
- **Валидации:** нет.
- **БД/модели:** нет (in-memory реестр под `threading.Lock`).
- **Интеграции:** косвенно — каждый провайдер при импорте проверяет свои ключи/модули (`has_module`, `env_flag`, `capabilities.py:26-45`).
- **Регистрация наблюдаемости:** `observability.py` тоже пишет в этот реестр (`observability.metrics/sentry/otel`).

### Sequence Diagram
```
Инженер -> GET /system/capabilities -> FastAPI capabilities
  -> for mod in providers: __import__(mod) -> record(mode)
  -> capabilities.report() -> снимок _registry + summary -> JSON
```

### Состояния
- Начальное: реестр частично заполнен (тем, что уже импортировано при старте/использовании).
- Промежуточное: форс-импорт модулей дозаполняет реестр.
- Конечное: полный снимок режимов.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| Провайдер отсутствует в `providers` | Импорт модуля упал | `except: pass` (`system.py:84-87`) — провайдер просто не появится | установить зависимость |
| Пустой/частичный отчёт | Модули не сделали `record` | summary занижен | проверить логи провайдера |

### Права доступа
Без ролей [ФАКТ: `system.py:71-72`]. Раскрывает наличие/отсутствие ключей и модулей (косвенно). [ПРЕДПОЛОЖЕНИЕ: чувствительная инфо для атакующего]

### Edge Cases
- Нет ни одного ключа/модуля → все провайдеры `fallback`/`disabled`, summary.real=0 — это штатная деградация capability-gating.
- Импорт тяжёлого модуля при первом запросе может быть медленным. [ПРЕДПОЛОЖЕНИЕ]
- Реестр глобальный — конкурентные запросы безопасны (Lock в `record/report`).

### Пример
Без ключей: `{"providers":{"asr":{"mode":"fallback","detail":"faster-whisper not installed"},"llm":{"mode":"fallback","detail":"OPENAI_API_KEY not set"},"observability.metrics":{"mode":"real","detail":"prometheus_client metrics registered"},...},"summary":{"real":1,"fallback":6,"disabled":3,"total":10}}` (значения иллюстративные).

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | GET /system/capabilities | форс-импорт + report() | JSON режимов + summary |

---

## 7. GET /system/config — текущая рантайм-конфигурация

### Общая информация
- **Название:** Get runtime config.
- **Назначение:** Вернуть текущие настройки сбора и параметры риск-движка (веса, пороги). [ФАКТ: `system.py:91-99`]
- **Для кого:** оператор/аналитик; UI — страница настроек (тумблер сбора, веса риск-движка).
- **Где расположен:** `GET /api/system/config`; UI `frontend/app/settings/page.tsx:42,118-184`.

### Бизнес-логика
Снимок настраиваемого поведения: включён ли автосбор (значение из БД `app_settings` с фолбэком на `settings.autocollect_enabled`), интервал и кап автосбора (статически из env), веса каналов риска `WEIGHTS` и пороги серьёзности `SEVERITY_BANDS`.

### Пошаговый сценарий
1. UI `useApi("/system/config")` (`page.tsx:42`).
   - **Backend:** `get_bool(db,"autocollect_enabled", settings.autocollect_enabled)` — читает `app_settings.key='autocollect_enabled'`; пусто → дефолт (`settings_store.py:23-27`).
   - Добавляет `autocollect_interval_seconds`, `autocollect_video_cap` (из env, `config.py`), `risk_weights = WEIGHTS`, `severity_bands` (`system.py:94-99`).
2. UI рендерит тумблер «Автономный сбор» с подписью «каждые {interval} с · лимит {cap} видео» (`page.tsx:123-146`), полосы весов (`162-172`) и бейджи порогов (`176-180`).

### Техническая реализация
- **API:** `GET /api/system/config`.
- **Ответ:** `{"autocollect_enabled":bool,"autocollect_interval_seconds":120,"autocollect_video_cap":220,"risk_weights":{speech:0.28,ocr:0.22,visual:0.18,metadata:0.12,network:0.20},"severity_bands":[{threshold:85,label:"critical"},{70,"high"},{45,"medium"},{0,"low"}]}` (`system.py:93-99`; значения — `risk_engine.py:68-100`).
- **Валидации:** нет.
- **БД/модели:** `AppSetting` (`app_settings`, PK `key`, `models.py:260-264`).
- **Интеграции:** нет.

### Sequence Diagram
```
Аналитик -> SettingsPage -> GET /system/config -> FastAPI get_config
  -> get_bool(db,"autocollect_enabled") -> Postgres app_settings
  -> + interval/cap (env) + WEIGHTS + SEVERITY_BANDS -> JSON -> UI (тумблер/веса/пороги)
```

### Состояния
- Начальное: UI Skeleton (`page.tsx:119,159`).
- Конечное: отрисованы настройки; тумблер отражает значение из БД/дефолта.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| 500 | Postgres недоступен (`get_db`) | исключение | health-check |
| Тумблер пуст | config ещё грузится | Skeleton | дождаться загрузки |

### Права доступа
Без ролей [ФАКТ: `system.py:91-92`]. dev — синтетический admin.

### Edge Cases
- После reseed (TRUNCATE app_settings) → `autocollect_enabled` снова дефолт (`true`).
- `interval`/`cap` неизменяемы через API (только env) — UI показывает их, но менять нельзя.
- `risk_weights` отдаёт статический `WEIGHTS`, НЕ `active_weights()` (рантайм-override из `_RUNTIME_WEIGHTS`) [ФАКТ: `system.py:97` использует `WEIGHTS`, а не `active_weights()`] — UI может показывать дефолтные веса, даже если применены рантайм-веса. [ПРЕДПОЛОЖЕНИЕ: расхождение/баг]

### Пример
`{"autocollect_enabled":true,"autocollect_interval_seconds":120,"autocollect_video_cap":220,"risk_weights":{"speech":0.28,"ocr":0.22,"visual":0.18,"metadata":0.12,"network":0.2},"severity_bands":[{"threshold":85,"label":"critical"},{"threshold":70,"label":"high"},{"threshold":45,"label":"medium"},{"threshold":0,"label":"low"}]}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Открыть /settings | GET /system/config | тумблер + веса + пороги |

---

## 8. POST /system/config — изменение настройки автосбора

### Общая информация
- **Название:** Update runtime config (autocollect toggle).
- **Назначение:** Включить/выключить автономный сбор, сохранив значение в `app_settings`. [ФАКТ: `system.py:102-109`]
- **Для кого:** оператор/администратор; UI — тумблер «Автономный сбор».
- **Где расположен:** `POST /api/system/config`; UI `frontend/app/settings/page.tsx:45-53,131-145`.

### Бизнес-логика
Единственная редактируемая через API настройка — флаг `autocollect_enabled`. Управляет тем, будет ли Celery beat запускать непрерывный сбор (потребляется в задачах автосбора, проверяющих `get_bool(...,"autocollect_enabled")`). [ПРЕДПОЛОЖЕНИЕ по назначению на основе `config.py` autocollect_*]

### Пошаговый сценарий
1. Пользователь кликает тумблер → `toggleAuto()` (`page.tsx:45-53`): `setBusy(true)`, `apiPost("/system/config",{autocollect_enabled: !config.autocollect_enabled})`, затем `reloadConfig()`.
2. **Backend** `update_config(body, db)`:
   - Валидация Pydantic `ConfigBody{autocollect_enabled:bool}` (`system.py:102-104`).
   - `set_setting(db,"autocollect_enabled","true"|"false")` — upsert строки в `app_settings` + `commit()` (`settings_store.py:14-20`).
   - Возврат `{"autocollect_enabled":body.autocollect_enabled}` (`system.py:109`).
3. UI снимает busy, перезагружает config — тумблер обновляется.

### Техническая реализация
- **API:** `POST /api/system/config`.
- **Тело:** `{"autocollect_enabled": true|false}`.
- **Ответ:** `{"autocollect_enabled": bool}`.
- **Валидации (Pydantic):** `ConfigBody.autocollect_enabled: bool` — обязательное; иное → 422.
- **БД/модели:** `AppSetting` upsert (`settings_store.set_setting`).
- **Очереди:** не запускает Celery напрямую; влияет на будущие beat-задачи через флаг.
- **События/audit:** POST логируется в `audit_logs` (метод/путь/IP/status).

### Sequence Diagram
```
Оператор -> клик тумблера -> toggleAuto -> apiPost POST /system/config {autocollect_enabled:!cur}
  -> FastAPI update_config -> set_setting upsert app_settings -> COMMIT
  -> {autocollect_enabled} -> reloadConfig (GET /system/config) -> UI обновлён
AuditMiddleware -> audit_logs
```

### Состояния
- Начальное: тумблер в текущем положении; busy=false.
- Промежуточное: busy=true (тумблер disabled, `page.tsx:133`).
- Конечное: значение в `app_settings` обновлено; тумблер отражает новое.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| 422 | Тело не содержит bool `autocollect_enabled` | FastAPI отклоняет | корректное тело |
| 500 | Сбой commit/Postgres | исключение; UI остаётся в busy до finally | повторить |
| UI «застрял» busy | Сетевая ошибка в apiPost | `finally{setBusy(false)}` снимает busy (`page.tsx:51-52`); но reloadConfig мог не выполниться | обновить вручную |

### Права доступа
Без ролей [ФАКТ: `system.py:106-107`]. dev — синтетический admin. **Изменение поведения сбора доступно без auth.** [ПРЕДПОЛОЖЕНИЕ: защищать прокси]

### Edge Cases
- Конкурентные тумблеры (две вкладки): last-write-wins (upsert), без оптимистичной блокировки. [ПРЕДПОЛОЖЕНИЕ]
- После reseed строка стирается → следующий GET вернёт дефолт, не последнее значение.
- Capability-gating: сам флаг не зависит от ключей; влияет на наличие/работу коллекторов.

### Пример
Текущее `true` → клик → `POST /system/config {"autocollect_enabled":false}` → ответ `{"autocollect_enabled":false}` → `app_settings('autocollect_enabled')='false'` → тумблер серый.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Клик тумблера | POST /system/config + upsert | значение в БД |
| 2 | — | reloadConfig | тумблер обновлён + audit_log |

---

## 9. GET /metrics — Prometheus-экспозиция

### Общая информация
- **Название:** Prometheus metrics endpoint.
- **Назначение:** Отдать метрики в формате Prometheus для скрейпинга. [ФАКТ: `observability.py:302-349`]
- **Для кого:** система мониторинга (Prometheus), SRE.
- **Где расположен:** `GET /metrics` (БЕЗ префикса `/api`, `include_in_schema=False`), монтируется в `instrument(app)` (`main.py:217`).

### Бизнес-логика
Наблюдаемость уровня платформы: латентности этапов AI-пайплайна, ingestion, OCR, глубина очереди Celery, отказы коллекторов, плюс LLM-метрики `amw_openai_*`. Модуль additive/defensive — при отсутствии `prometheus_client` отдаёт текстовую заглушку, не падает.

### Пошаговый сценарий
1. Prometheus шлёт `GET /metrics`.
   - **Backend:** если нет `prometheus_client` → `Response("# prometheus_client not installed\n", text/plain)` (`observability.py:327-331`).
   - Иначе `_refresh_queue_depth()` (опортунистически читает длину Redis-списка `celery` через брокер, `352-377`), затем `generate_latest(REGISTRY)` с `CONTENT_TYPE_LATEST` (`332-347`).
2. Метрики создаются лениво в `_ensure_metrics()` (одноразово, под Lock): `ingestion_latency_seconds`, `ai_stage_latency_seconds{stage}`, `ocr_latency_seconds`, `celery_queue_depth{queue}`, `collector_failures_total{collector}` (`48-114`). Регистрирует capability `observability.metrics → real` (`113`).

### Техническая реализация
- **API:** `GET /metrics`. Тела нет.
- **Ответ:** Prometheus text exposition (`text/plain; version=…`) или заглушка-комментарий.
- **Валидации:** нет.
- **БД/модели:** нет. Источник — глобальный Prometheus REGISTRY + Redis (для queue depth).
- **Метрики:** перечислены выше + `amw_openai_calls_total/tokens_total/latency_seconds` (`llm_budget.py:118-141`).
- **Заполнение метрик:** `track(stage)` (контекст-таймер этапов, `121-149`), `observe_ingestion`/`track_ingestion` (`151-172`), `set_queue_depth` (`175-183`), `record_collector_failure` (`186-194`) — вызываются из пайплайна/коллекторов.
- **Сопутствующее в `instrument`:** инициализация Sentry (если `SENTRY_DSN`) и OpenTelemetry (если `OTEL_EXPORTER_OTLP_ENDPOINT`), обе capability-gated и defensive (`200-296`).

### Sequence Diagram
```
Prometheus -> GET /metrics -> FastAPI metrics()
  -> has_module(prometheus_client)?
       нет -> текстовая заглушка
       да -> _refresh_queue_depth() -> (Redis LLEN celery) -> set_queue_depth
           -> generate_latest(REGISTRY) -> экспозиция метрик
```

### Состояния
- Начальное: метрики могут быть нулевыми (ещё не наблюдались события).
- Промежуточное: refresh queue depth.
- Конечное: текстовая экспозиция текущих значений.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| Заглушка вместо метрик | `prometheus_client` не установлен | 200 + комментарий (`327-331`) | установить пакет |
| Нет обновления queue depth | Брокер не Redis / Redis/celery недоступны | `_refresh_queue_depth` тихо no-op (`358-377`) | проверить брокер |
| Endpoint отсутствует | `instrument` упал на монтировании | try/except в main (`main.py:218-219`) логирует, бут продолжается | логи `amw.observability` |

### Права доступа
Без ролей и без auth (служебный, `include_in_schema=False`) [ФАКТ: `observability.py:325`]. Должен быть доступен только сети мониторинга. [ПРЕДПОЛОЖЕНИЕ: ограничивать на прокси]

### Edge Cases
- Стрипнутый образ без `prometheus_client` → заглушка, всё остальное работает (capability-gating `observability.metrics → disabled`, `64`).
- Брокер не Redis → queue depth не обновляется (`366-367`).
- Конкурентный первый вызов → инициализация метрик защищена `_lock` + флагом `_metrics_ready` (`58-61`).
- Sentry/OTel не настроены → `disabled`, метрики продолжают работать независимо.

### Пример
`GET /metrics` (prometheus_client установлен):
```
# HELP ai_stage_latency_seconds Per-stage AI processing latency in seconds.
ai_stage_latency_seconds_bucket{stage="ocr",le="0.5"} 12
...
celery_queue_depth{queue="celery"} 3
collector_failures_total{collector="tiktok"} 1
amw_openai_tokens_total{op="summary"} 1234
```

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Prometheus scrape /metrics | refresh queue depth + generate_latest | текстовая экспозиция метрик |

---

## Служебные функции/фоновые механизмы домена

### A. `instrument(app)` — точка входа наблюдаемости
- **Назначение:** при старте монтирует `/metrics`, поднимает Sentry/OTel. Never-raises (`observability.py:302-349`). Вызывается в `main.py:217`. Регистрирует режимы в capability-реестре: `observability.sentry/otel/metrics`.
- **Capability-gating:** Sentry только при `SENTRY_DSN` и наличии `sentry_sdk`; OTel только при `OTEL_EXPORTER_OTLP_ENDPOINT` и наличии opentelemetry-пакетов; иначе `disabled`/`fallback` (`204-296`).

### B. `track / observe_ingestion / set_queue_depth / record_collector_failure`
- Хелперы записи метрик; всё best-effort (no-op без prometheus_client). `track` всегда измеряет `elapsed`, даже без метрик (`120-149`).

### C. `_refresh_queue_depth()`
- Опортунистическое чтение длины Redis-списка `celery` через брокер при каждом `/metrics` (`352-377`). [ПРЕДПОЛОЖЕНИЕ: только дефолтная очередь `celery`, кастомные очереди не учитываются.]

### D. `capabilities.record/report/has_module/env/env_flag`
- Единый реестр режимов провайдеров под `threading.Lock` (`capabilities.py:48-69`); используется системой `/system/capabilities` и `observability`.

### E. `settings_store.get_setting/set_setting/get_bool`
- DB-backed key/value поверх `app_settings`; `set_setting` делает upsert+commit (`settings_store.py:9-27`). Используется `/system/config` (autocollect) и (по комментарию `risk_engine.py:78-79`) для рантайм-весов риска.

### F. `seed.seed/stats` (стартовый seed)
- При `seed_on_startup=true` (дефолт) seed выполняется на старте (`main.py:131-135`). `reset_db_on_startup`/`run_migrations_on_startup` по умолчанию OFF (`config.py`). `stats()` — read-only, `seed(force)` — деструктивный TRUNCATE+regen (см. пункты 1-2).

### G. `AuditMiddleware`
- Логирует все мутации (POST/PUT/PATCH/DELETE) в `audit_logs` (actor из bearer или `anonymous`, метод/путь/IP/status_code/query), best-effort, never-break (`security/audit.py:100-141`). Покрывает все три POST в домене.

---

## Сводные замечания по домену (cross-cutting)

- **Безопасность:** [ФАКТ] ни один endpoint admin/system не использует `require_role`. Деструктивные `POST /admin/reseed` (TRUNCATE всего), `POST /admin/sync-graph` и изменение конфигурации доступны без аутентификации на уровне приложения; защита возможна лишь сетью/прокси. `/metrics` и `/system/health|capabilities` раскрывают инфраструктурные детали. [ПРЕДПОЛОЖЕНИЕ: это основной риск домена.]
- **Расхождение GET /system/config:** отдаёт статический `WEIGHTS`, а не `active_weights()` рантайм-override (`system.py:97` vs `risk_engine.py:79-93`) — потенциальное несоответствие UI и фактических весов. [ПРЕДПОЛОЖЕНИЕ]
- **`celery_broker` в health** = пинг Redis, не воркера (`system.py:48-49`) — «up» не гарантирует живой воркер. [ФАКТ + ПРЕДПОЛОЖЕНИЕ интерпретации]
- **reseed стирает app_settings** (TRUNCATE всех таблиц), сбрасывая пользовательский тумблер autocollect к дефолту. [ФАКТ: `seed.py:156-163`]
- **Graceful degradation (capability-gating)** реализована повсеместно: Neo4j (sync→`False`), Redis (llm-usage→0/`disabled`, queue depth→no-op), prometheus_client (заглушка), Sentry/OTel (`disabled`), провайдеры (`fallback`). [ФАКТ]

**Прочитанные файлы:** `/var/www/ai-media-watch/backend/app/routers/admin.py`, `/var/www/ai-media-watch/backend/app/routers/system.py`, `/var/www/ai-media-watch/backend/app/observability.py`, `/var/www/ai-media-watch/backend/app/capabilities.py`, `/var/www/ai-media-watch/backend/app/settings_store.py`, `/var/www/ai-media-watch/backend/app/seed.py`, `/var/www/ai-media-watch/backend/app/config.py`, `/var/www/ai-media-watch/backend/app/llm_budget.py`, `/var/www/ai-media-watch/backend/app/neo4j_client.py`, `/var/www/ai-media-watch/backend/app/graph_builder.py`, `/var/www/ai-media-watch/backend/app/risk_engine.py`, `/var/www/ai-media-watch/backend/app/main.py`, `/var/www/ai-media-watch/backend/app/models.py`, `/var/www/ai-media-watch/backend/app/security/audit.py`, `/var/www/ai-media-watch/backend/app/security/auth.py`, `/var/www/ai-media-watch/frontend/app/settings/page.tsx`, `/var/www/ai-media-watch/frontend/app/ops/page.tsx`.


---

## Домен: Аутентификация, роли, GDPR, безопасность (rate-limit, audit)

### Обзор домена и сквозные факты

- [ФАКТ] Все роутеры монтируются с префиксом `/api` (`backend/app/main.py:244`, `main.py:250`). Роутеры `auth` и `gdpr` объявляют пути без префикса (`backend/app/routers/auth.py:121`, `gdpr.py:47`), поэтому фактические URL: `/api/auth/register`, `/api/auth/login`, `/api/auth/refresh`, `/api/auth/me`, `/api/auth/seed-admin`, `/api/gdpr/delete`, `/api/gdpr/export`.
- [ФАКТ] Фронтенд обращается к `API_BASE = "/backend/api"` (`frontend/lib/api.ts:8`); комментарий указывает на rewrite `/backend/* -> ${BACKEND_INTERNAL_URL}/*`. То есть `/backend/api/auth/login` проксируется в `/api/auth/login`. [ПРЕДПОЛОЖЕНИЕ] Сам rewrite описан в `next.config`, который в задаче не читался.
- [ФАКТ] Весь слой безопасности opt-in и гейтится флагом `AUTH_ENABLED` (по умолчанию `false`), см. `backend/app/security/__init__.py:22-24` и `env_flag` (`capabilities.py:37-41`).
- [ФАКТ] Capability-gating дополнительно по модулям: JWT через `python-jose` (`has_module("jose")`, `auth.py:84-85`, `security/auth.py:124-134`), хеширование через `passlib/bcrypt` с детерминированным фолбэком `sha256$` (`security/auth.py:71-118`), rate-limit через `slowapi` (`security/ratelimit.py:25-52`).
- [ФАКТ] Роли: `ROLES = ("admin", "analyst", "viewer")` (`security/auth.py:31`). `admin` неявно удовлетворяет любому требованию роли (`require_role._dependency`, `security/auth.py:267`).
- [ФАКТ] При `AUTH_ENABLED=false` `get_current_user` возвращает синтетического админа `SYNTHETIC_ADMIN` (`security/auth.py:35-41`, `237-238`), поэтому все защищённые endpoint'ы работают без токена.
- [ФАКТ] `AuditMiddleware` логирует все мутирующие запросы (POST/PUT/PATCH/DELETE) после ответа (`security/audit.py:100-122`), а `register_rate_limiting`/`AuditMiddleware` подключаются в `main.py:200-209`.
- [ФАКТ] Таблицы: `users`, `audit_logs`, `refresh_tokens` (`security/models.py:25-56`) — аддитивные, не трогают существующие.

---

## 1. POST /auth/register — регистрация пользователя

### Общая информация
- Название: Регистрация пользователя.
- Назначение: создать учётную запись (email, пароль, роль) в таблице `users`.
- Для кого: на бэкенде не защищён `require_role` — вызывается без авторизации [ФАКТ] (`auth.py:121-122`, нет зависимости `require_role`). На фронте форма размещена на странице «Пользователи и роли», которая по смыслу для admin/analyst [ПРЕДПОЛОЖЕНИЕ].
- Где расположен: endpoint `backend/app/routers/auth.py:121-144`; UI — `frontend/app/users/page.tsx:50-76,133-189`.

### Бизнес-логика
- Решает задачу заведения операторов платформы с назначением роли доступа.
- Используется при первичной настройке и при добавлении новых аналитиков/наблюдателей администратором.
- Поддерживает RBAC: созданная роль далее определяет доступ к GDPR и иным защищённым endpoint'ам.

### Пошаговый сценарий
1. Пользователь на `/users` вводит email, пароль (minLength=6 в UI, `users/page.tsx:158`), выбирает роль (`viewer/analyst/admin`, `users/page.tsx:166-170`) и жмёт «Создать».
   - Frontend: `onSubmit` вызывает `apiPost<RegisterResp>("/auth/register", {email,password,role})` (`users/page.tsx:55-59`); `apiPost` шлёт POST на `/backend/api/auth/register` с `Content-Type: application/json` и (если есть) `Authorization: Bearer` (`lib/api.ts:35-43,22-25`).
   - Backend: Pydantic `RegisterIn` валидирует email регуляркой `_EMAIL_RE` и приводит к lower-case (`auth.py:49-67`), пароль `min_length=6` (`auth.py:61`). Роль нормализуется: если не в `ROLES`, ставится `viewer` (`auth.py:123`).
2. Проверка уникальности: `db.query(User).filter(User.email == ...)`; если найден — `409 CONFLICT` (`auth.py:124-126`).
3. Создание: `hash_password` (bcrypt или sha256-фолбэк), запись `User(is_active=True)`, commit/refresh (`auth.py:128-137`); при ошибке БД — rollback и `400` (`auth.py:138-141`).
4. Аудит: `write_audit(actor=user.email, action="REGISTER", resource="/auth/register")` (`auth.py:143`). Параллельно `AuditMiddleware` также логирует POST-запрос (`audit.py:106-118`).
5. Ответ: `{id, email, role, is_active}` (`auth.py:144`); фронт добавляет в список «Созданные пользователи (в этой сессии)» (`users/page.tsx:60`).

### Техническая реализация
- API: `POST /api/auth/register`.
- Тело: `{"email": str, "password": str(>=6), "role": "viewer"|"analyst"|"admin"}`.
- Ответ: `{"id": int, "email": str, "role": str, "is_active": bool}`.
- Валидации (Pydantic `RegisterIn`, `auth.py:59-67`): email по `^[^@\s]+@[^@\s]+\.[^@\s]+$`, lower-case; пароль ≥6; роль — строка (фильтр по `ROLES` уже в коде).
- Бизнес-правила: дубликат email → 409; неизвестная роль → понижается до `viewer`.
- Таблицы/модели: `users` (`security/models.py:25-33`; `email` UNIQUE+index).
- Очереди: нет.
- События: `write_audit` REGISTER + middleware-запись.
- Интеграции: `passlib/bcrypt` (с фолбэком sha256); `record("security.password", "real|fallback")` (`security/auth.py:96-102`).

### Sequence Diagram
Пользователь -> Форма `/users` -> `apiPost("/auth/register")` -> POST `/api/auth/register` -> `RegisterIn`(валидация) -> `db.query(User)`(уникальность) -> `hash_password` -> INSERT `users` -> `write_audit` -> `AuditMiddleware` (INSERT `audit_logs`) -> `{id,email,role,is_active}` -> карточка «Созданные пользователи».

### Состояния
- Начальное: пользователя нет в `users`.
- Промежуточные: валидация → проверка уникальности → хеширование → INSERT.
- Конечное: активная запись `is_active=true`; в случае конфликта/ошибки — без изменений (rollback).

### Ошибки
| Ошибка | Причина | Реакция системы | Способ исправления |
|---|---|---|---|
| 422 Unprocessable Entity | Невалидный email / пароль <6 / отсутствует поле | Pydantic-ответ с деталями | Исправить ввод |
| 409 Conflict | Email уже зарегистрирован | `HTTPException(409,"Email already registered")` (`auth.py:126`); UI: «Пользователь с таким email уже существует» (`users/page.tsx:67`) | Использовать другой email |
| 400 Bad Request | Ошибка БД при INSERT (напр. гонка по UNIQUE) | rollback + `400 "Could not create user"` (`auth.py:141`) | Повторить; проверить БД |
| Сетевой сбой | Недоступен бэкенд/прокси | `apiPost` бросает `Error("... failed: <status>")` (`lib/api.ts:41`); UI: «Ошибка при создании пользователя» | Повторить |

### Права доступа
- [ФАКТ] Endpoint НЕ защищён `require_role` — публично создаёт пользователя любой роли, включая `admin`. Это потенциальная привилегий-эскалация при включённом AUTH [ПРЕДПОЛОЖЕНИЕ: вероятно недосмотр, т.к. `seed-admin` и GDPR защищены/гейтятся, а register нет].
- При `AUTH_ENABLED=false` это неважно (всё под синтетическим админом); при `true` — любой неаутентифицированный может создать `admin`.

### Edge Cases
- Пустые данные: 422.
- Некорректный email: 422 (регулярка отклоняет).
- Дубликаты: 409 (или 400 при гонке на UNIQUE-индексе).
- Конкурентные действия: два параллельных INSERT одного email — один пройдёт, второй упадёт на UNIQUE → 400.
- Потеря соединения: ошибка на фронте, запись могла/не могла создаться (не идемпотентно).
- Деградация: нет `passlib` → пароль хешируется sha256-фолбэком (`security/auth.py:84-100`) — слабее bcrypt, но поток работает.

### Пример
POST `/api/auth/register` `{"email":"Analyst@Bank.kz","password":"s3cret1","role":"analyst"}` → email нормализуется в `analyst@bank.kz` → ответ `{"id":7,"email":"analyst@bank.kz","role":"analyst","is_active":true}`; в `audit_logs` две строки (REGISTER + POST).

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Ввод email/пароль/роль | Pydantic-валидация, нормализация email/роли | Данные приняты |
| 2 | Submit | Проверка уникальности | Нет дубликата |
| 3 | — | Хеширование, INSERT users | Запись создана |
| 4 | — | write_audit + middleware | 2 строки audit |
| 5 | — | Ответ JSON | Карточка в списке |

---

## 2. POST /auth/login — вход и выдача токенов

### Общая информация
- Название: Аутентификация и выдача токенов.
- Назначение: проверить учётные данные и вернуть access+refresh JWT.
- Для кого: любой зарегистрированный активный пользователь.
- Где: endpoint `auth.py:147-158`; UI — `frontend/app/login/page.tsx:36-58`.

### Бизнес-логика
- Решает задачу получения bearer-токена для доступа к защищённым endpoint'ам при `AUTH_ENABLED=true`.
- Используется на странице входа `/login`.
- Поддерживает сессионную модель с ротацией refresh-токенов.

### Пошаговый сценарий
1. Пользователь вводит email/пароль и жмёт «Войти» (`login/page.tsx:104-142`).
   - Frontend: `apiPost<LoginResp>("/auth/login", {email,password})` (`login/page.tsx:42`).
   - Backend: проверка `_jwt_ready()` → если `jose` нет, сразу `{"status":"disabled", "reason":"JWT unavailable..."}` (`auth.py:149-150`).
2. Поиск пользователя по email; если `None`, неактивен или пароль неверный → `401 "Invalid credentials"` (`auth.py:152-154`). `verify_password` маршрутизирует по префиксу `sha256$` либо bcrypt (`security/auth.py:105-118`).
3. `_issue_tokens`: генерация access (`create_access_token`, TTL `ACCESS_TTL_MIN`, по умолчанию 30 мин) и refresh (`create_refresh_token`, TTL `REFRESH_TTL_DAYS`, по умолчанию 14 дней) (`security/auth.py:146-170`, `52-65`). Refresh сохраняется в `refresh_tokens` (best-effort, ошибки гасятся) (`auth.py:94-107`).
4. Аудит LOGIN (`auth.py:157`) + middleware.
5. Фронт: при наличии `access_token` → `setToken` в localStorage (`amw_token`) и `router.push("/")` (`login/page.tsx:43-47`, `lib/api.ts:16-18`). Если ответ `disabled`/без токена → показ `reason` (`login/page.tsx:48-52`).

### Техническая реализация
- API: `POST /api/auth/login`.
- Тело: `{"email": str, "password": str}` (`LoginIn`, `auth.py:70-77`; email нормализуется).
- Ответ (успех): `{access_token, refresh_token, token_type:"bearer", role, email}` (`auth.py:109-115`). При недоступном JWT: `{"status":"disabled","reason":...}`.
- Валидации: email-регулярка; пароль без min_length (в отличие от register).
- Бизнес-правила: неактивный пользователь не входит; access — HS256 с `JWT_SECRET` (`security/auth.py:48-49,30`).
- Таблицы: `users` (чтение), `refresh_tokens` (запись).
- Очереди: нет.
- События: write_audit LOGIN + middleware POST.
- Интеграции: `python-jose` (HS256), `passlib/bcrypt`.

### Sequence Diagram
Пользователь -> Форма `/login` -> `apiPost("/auth/login")` -> POST `/api/auth/login` -> `_jwt_ready()` -> SELECT users -> `verify_password` -> `_issue_tokens`(JWT + INSERT refresh_tokens) -> write_audit -> `{access_token,...}` -> `setToken`(localStorage) -> redirect `/`.

### Состояния
- Начальное: аноним без токена.
- Промежуточные: проверка JWT-готовности → проверка кредов → генерация токенов → сохранение refresh.
- Конечное: токен в localStorage, переход на главную; либо ошибка/disabled.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| `{"status":"disabled"}` (HTTP 200) | Нет `python-jose` | Возврат envelope, токены не выдаются (`auth.py:150`); UI показывает reason | Установить python-jose / включить AUTH |
| 401 | Нет пользователя / неактивен / неверный пароль | `HTTPException(401,"Invalid credentials")` (`auth.py:154`); UI: «Неверный email или пароль» (`login/page.tsx:53-54`) | Проверить креды |
| 422 | Невалидный email | Pydantic | Исправить ввод |
| verify=false при bcrypt без passlib | Хеш bcrypt, но `passlib` отсутствует | `verify_password` возвращает False (`security/auth.py:111-113`) → 401 | Установить passlib |

### Права доступа
- Публичный (по определению — вход). При `AUTH_ENABLED=false` login технически работает (если есть jose), но не обязателен — UI/`/auth/me` всё равно отдают синтетического админа.

### Edge Cases
- Пустые поля: 422/401.
- Конкурентные логины: создаются несколько валидных refresh-токенов (множественные сессии допустимы).
- Потеря соединения: фронт ловит, показывает ошибку; токен не сохранён.
- Деградация: нет jose → `disabled`; нет passlib но хеш sha256-фолбэка → вход работает (фолбэк-verify, `security/auth.py:108-109`); сбой записи refresh_tokens гасится, access всё равно выдаётся (refresh не сможет валидироваться позже → 401 на refresh).
- Несовпадение хеша: пользователь создан с bcrypt, затем passlib удалён → вход невозможен (401).

### Пример
POST `/api/auth/login` `{"email":"admin@kaztbu.kz","password":"Adm1n!"}` (jose установлен) → `{"access_token":"eyJ...","refresh_token":"eyJ...","token_type":"bearer","role":"admin","email":"admin@kaztbu.kz"}` → localStorage `amw_token` установлен → редирект `/`.

### Таблица
| Этап | Действие пользователя | Обработка системы | Результат |
|---|---|---|---|
| 1 | Ввод кредов | `_jwt_ready`, валидация | Готовность проверена |
| 2 | Войти | SELECT users + verify_password | Креды подтверждены/401 |
| 3 | — | Выпуск JWT + INSERT refresh | Токены выданы |
| 4 | — | Аудит | Строки audit |
| 5 | — | setToken + redirect | Сессия активна |

---

## 3. POST /auth/refresh — ротация refresh-токена

### Общая информация
- Название: Обновление сессии (rotation).
- Назначение: по валидному refresh-токену выдать новую пару токенов, отозвав старый.
- Для кого: аутентифицированный пользователь с действующим refresh-токеном.
- Где: endpoint `auth.py:161-193`. [ФАКТ] На фронте прямого вызова `/auth/refresh` нет (нет упоминаний в `lib/api.ts`/страницах) — фронт хранит только access (`setToken`), refresh не сохраняется клиентом. [ПРЕДПОЛОЖЕНИЕ] Ротация задумана для будущего клиента/внешних интеграций.

### Бизнес-логика
- Продление сессии без повторного ввода пароля; ротация (revoke старого) ограничивает риск компрометации refresh-токена.
- Используется при истечении access-токена.

### Пошаговый сценарий
1. Клиент шлёт `{"refresh_token": "..."}` (`RefreshIn`, `auth.py:80-81`).
2. `_jwt_ready()` → если нет jose, `{"status":"disabled"}` (`auth.py:163-164`).
3. `decode_token`: должен распарситься и `type=="refresh"`, иначе `401 "Invalid refresh token"` (`auth.py:166-168`).
4. Проверка в БД: токен есть в `refresh_tokens` и не `revoked`, иначе `401 "Refresh token revoked or unknown"` (`auth.py:170-176`); проверка `expires_at` (naive UTC) — иначе `401 "Refresh token expired"` (`auth.py:177-178`).
5. Проверка пользователя активен (`auth.py:180-182`).
6. Ротация: `stored.revoked = True; commit` (ошибки гасятся), затем `_issue_tokens` (новая пара + новый INSERT) (`auth.py:184-191`).
7. Аудит REFRESH + middleware; ответ — новая пара.

### Техническая реализация
- API: `POST /api/auth/refresh`.
- Тело: `{"refresh_token": str}`.
- Ответ: как у login `{access_token, refresh_token, token_type, role, email}` либо `{"status":"disabled"}`.
- Валидации: Pydantic минимальная (строка); основная — `decode_token` + `type=="refresh"` + БД-состояние.
- Бизнес-правила: одноразовость (revoke при использовании); двойная проверка истечения (JWT `exp` и колонка `expires_at`).
- Таблицы: `refresh_tokens` (чтение, update revoked, insert нового), `users` (чтение).
- События: write_audit REFRESH + middleware.

### Sequence Diagram
Клиент -> POST `/api/auth/refresh` -> `_jwt_ready` -> `decode_token`(type=refresh) -> SELECT refresh_tokens (revoked?/expired?) -> SELECT users(active?) -> UPDATE revoked=true -> `_issue_tokens`(новый JWT + INSERT) -> write_audit -> новая пара токенов.

### Состояния
- Начальное: валидный неотозванный refresh.
- Промежуточные: декодирование → проверка БД → revoke старого.
- Конечное: старый revoked=true, новая пара активна; либо 401 без изменений.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| `{"status":"disabled"}` (200) | Нет jose | Envelope (`auth.py:164`) | Установить python-jose |
| 401 Invalid refresh token | Не парсится / `type!=refresh` (напр. передали access) | `auth.py:168` | Передать корректный refresh |
| 401 revoked or unknown | Токена нет в БД или уже использован/отозван | `auth.py:176` | Повторный login |
| 401 expired | `expires_at` в прошлом | `auth.py:178` | Повторный login |
| 401 User no longer active | Пользователь деактивирован/удалён (в т.ч. GDPR) | `auth.py:182` | — |

### Права доступа
- Не использует `require_role`; авторизует сам факт владения валидным refresh-токеном. Роль наследуется из claims/`users`.

### Edge Cases
- Повторное использование одного refresh (replay): второй вызов → 401 (revoked) — защита от повтора.
- Гонка двух одновременных refresh с одним токеном: оба читают `revoked=false`, оба могут пройти до commit (нет атомарной блокировки/`UPDATE ... WHERE revoked=false`) — [ПРЕДПОЛОЖЕНИЕ] возможна двойная выдача при гонке.
- Сравнение времени: `expires_at` хранится как naive (`auth.py:100`), сравнение с `datetime.now(timezone.utc).replace(tzinfo=None)` (`auth.py:177`) — согласовано, но зависит от UTC-сервера.
- Деградация: сбой записи refresh при login → его нельзя обновить (401 unknown).

### Пример
POST `/api/auth/refresh` `{"refresh_token":"eyJ...refresh"}` → старый помечается revoked, ответ новая пара; повтор того же запроса → `401 "Refresh token revoked or unknown"`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Отправка refresh | jose-готовность, decode | type=refresh подтверждён |
| 2 | — | SELECT refresh_tokens | Не отозван/не истёк |
| 3 | — | SELECT users | Активен |
| 4 | — | revoke старого + новая пара | Ротация выполнена |

---

## 4. GET /auth/me — текущий принципал

### Общая информация
- Название: Получение текущего пользователя.
- Назначение: вернуть принципала и флаг `auth_enabled`.
- Для кого: фронтенд (auth-menu, страница users).
- Где: endpoint `auth.py:196-198`; UI — `frontend/components/auth-menu.tsx:28-31`, `frontend/app/users/page.tsx:38`.

### Бизнес-логика
- Определяет, кто вошёл, и нужно ли показывать кнопку «Выйти»/роль; индикатор включённости AUTH.
- Используется при загрузке шапки и страницы пользователей.

### Пошаговый сценарий
1. Frontend: `useApi<MeResp>("/auth/me")` (`users/page.tsx:38`) или `apiGet("/auth/me")` (`auth-menu.tsx:28`). Заголовок `Authorization: Bearer` добавляется, если токен есть (`lib/api.ts:22-25`).
2. Backend: `get_current_user` (`security/auth.py:228-254`):
   - `AUTH_ENABLED=false` → синтетический admin `{"id":0,"email":"system@local","role":"admin","is_active":true,"synthetic":true}` (`security/auth.py:35-41,237-238`).
   - `AUTH_ENABLED=true` без bearer → `401 "Missing bearer token"` (`security/auth.py:240-245`).
   - С bearer → `_load_principal_from_token`: декод access, проверка `type==access`, БД-lookup пользователя; если нет/неактивен → `401 "Invalid or expired token"` (`security/auth.py:190-254`). При сбое БД доверяет claims (`security/auth.py:217-225`).
3. Ответ: `{"user": <principal>, "auth_enabled": bool}` (`auth.py:198`).
4. UI: показывает email/роль; если ошибка — auth-menu просто продолжает показывать logout (`auth-menu.tsx:32-34`).

### Техническая реализация
- API: `GET /api/auth/me`. Тело: нет.
- Ответ: `{"user":{"id","email","role","is_active","synthetic"}|claims, "auth_enabled": bool}`.
- Валидации: bearer-схема `HTTPBearer(auto_error=False)` (`security/auth.py:45`).
- Бизнес-правила: синтетический админ при выключенном AUTH; admin-роль для disabled-режима.
- Таблицы: `users` (best-effort lookup).
- События: GET — middleware НЕ логирует (только мутирующие, `audit.py:21,106`).

### Sequence Diagram
Frontend -> `apiGet("/auth/me")`(+Bearer?) -> GET `/api/auth/me` -> `get_current_user` -> [AUTH off: synthetic admin] / [AUTH on: decode_token + SELECT users] -> `{user, auth_enabled}` -> UI рендерит email/роль.

### Состояния
- Начальное: запрос без/с токеном.
- Конечное: принципал (реальный или синтетический) либо 401.

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| 401 Missing bearer token | AUTH on, токена нет | `security/auth.py:241` | Войти |
| 401 Invalid or expired token | Невалидный/просроченный access, нет пользователя, неактивен | `security/auth.py:249` | Перелогиниться |
| Тихая деградация | Сбой БД при lookup | Доверяет claims, возвращает принципала (`security/auth.py:218-225`) | — |

### Права доступа
- Доступен всем (любая роль); при выключенном AUTH — синтетический admin.

### Edge Cases
- Токен access валиден, но пользователь удалён/деактивирован (в т.ч. через GDPR) → 401.
- Передан refresh вместо access → `type!=access` → 401.
- Несоответствие фронта: UI читает `user.email`/`user.sub` (`users/page.tsx:48`), хотя бэкенд возвращает `email`/`role` (не `sub`) — fallback на `sub` остаётся пустым, что нормально [ФАКТ].
- При выключенном AUTH `synthetic:true` — UI показывает «Авторизация отключена» (`users/page.tsx:106-108`).

### Пример
AUTH off → `{"user":{"id":0,"email":"system@local","role":"admin","is_active":true,"synthetic":true},"auth_enabled":false}`. AUTH on с валидным токеном → `{"user":{"id":7,"email":"analyst@bank.kz","role":"analyst","is_active":true,"synthetic":false},"auth_enabled":true}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Загрузка шапки | apiGet + Bearer? | Запрос отправлен |
| 2 | — | get_current_user | Принципал/401 |
| 3 | — | Ответ | Email/роль в UI |

---

## 5. POST /auth/seed-admin — бутстрап администратора

### Общая информация
- Название: Создание/повышение администратора.
- Назначение: идемпотентно создать админа из `ADMIN_EMAIL`/`ADMIN_PASSWORD` (или из тела запроса).
- Для кого: первичная настройка; вызывается с `/login` («Создать первого администратора»).
- Где: endpoint `auth.py:201-243`; UI — `login/page.tsx:60-84,144-158`.

### Бизнес-логика
- Решает проблему «курицы и яйца»: как создать первого admin без существующего admin.
- Используется при развёртывании.
- Идемпотентность: повторный вызов обновляет роль/пароль/активность существующего (`auth.py:228-232`).

### Пошаговый сценарий
1. Пользователь жмёт «Создать первого администратора» → `apiPost("/auth/seed-admin", {})` (`login/page.tsx:65`).
2. Backend: `email/password` из тела или env (`auth.py:208-210`). Если оба пусты → `{"status":"disabled","reason":"ADMIN_EMAIL / ADMIN_PASSWORD not configured"}` (`auth.py:211-215`).
3. Поиск пользователя: если нет — создаёт `role="admin", is_active=True`; если есть — повышает до admin, активирует, перезаписывает пароль (`auth.py:217-232`).
4. commit/refresh; при ошибке — rollback + `400 "Could not seed admin"` (`auth.py:234-240`).
5. Аудит SEED_ADMIN + middleware; ответ `{id,email,role,created}` (`auth.py:242-243`).
6. UI: при `disabled` показывает reason; иначе сообщение «Администратор готов: <email>» и подставляет email в форму (`login/page.tsx:66-78`).

### Техническая реализация
- API: `POST /api/auth/seed-admin`. Тело: опционально `{"email","password"}` (`Body(default=None)`, `auth.py:202`).
- Ответ: `{id,email,role:"admin",created:bool}` или `{"status":"disabled",...}`.
- Валидации: нет Pydantic-схемы — сырой dict; email не валидируется регуляркой (в отличие от register).
- Бизнес-правила: идемпотентность; всегда admin.
- Таблицы: `users` (insert/update).
- События: write_audit SEED_ADMIN + middleware POST.
- Интеграции: `hash_password` (bcrypt/sha256).

### Sequence Diagram
Пользователь -> кнопка `/login` -> `apiPost("/auth/seed-admin",{})` -> POST `/api/auth/seed-admin` -> env ADMIN_*/тело -> SELECT users -> INSERT|UPDATE admin -> write_audit -> `{id,email,role,created}` -> сообщение в UI.

### Состояния
- Начальное: админа может не быть.
- Конечное: активный admin с заданным паролем; либо disabled (нет env).

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| `{"status":"disabled"}` (200) | Нет ADMIN_EMAIL/ADMIN_PASSWORD и пустое тело | Envelope (`auth.py:212-215`); UI reason | Задать env или передать email/password в теле |
| 400 | Ошибка БД | rollback + `400` (`auth.py:240`) | Проверить БД |
| Сетевой сбой | Прокси/бэкенд недоступен | UI: «Не удалось создать администратора» (`login/page.tsx:80`) | Повторить |

### Права доступа
- [ФАКТ] НЕ защищён `require_role` — публичный. Любой может вызвать; при наличии `ADMIN_*` в env это создаст/перезапишет админ-пароль на значение из env. Если передать `{email,password}` в теле — можно создать произвольного админа без авторизации [ФАКТ, риск; ПРЕДПОЛОЖЕНИЕ что это осознанный bootstrap-компромисс, но в проде опасно].

### Edge Cases
- Пустое тело + нет env → disabled.
- Повторный вызов → `created:false`, пароль/роль перезаписаны (сброс пароля!).
- Конкурентные вызовы → возможна гонка на UNIQUE(email) → 400 у одного.
- Невалидный email в теле → запишется как есть (нет валидации) → потенциально «битый» email в `users`.
- Деградация: нет passlib → sha256-хеш админа.

### Пример
env `ADMIN_EMAIL=root@amw.io`, `ADMIN_PASSWORD=Sup3r!`. POST `/api/auth/seed-admin {}` → `{"id":1,"email":"root@amw.io","role":"admin","created":true}`. Повтор → `{"id":1,...,"created":false}`.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Клик «Создать админа» | env/тело резолв | Креды получены/disabled |
| 2 | — | SELECT users | Найден/нет |
| 3 | — | INSERT/UPDATE admin | Админ готов |
| 4 | — | write_audit | Строка audit |

---

## 6. POST /gdpr/delete — право на забвение (анонимизация)

### Общая информация
- Название: Каскадная анонимизация субъекта (право на удаление).
- Назначение: необратимо обезличить PII субъекта во всех связанных таблицах, сохранив целостность расследований.
- Для кого: только `admin` (`require_role("admin")`, `gdpr.py:51`).
- Где: endpoint `backend/app/routers/gdpr.py:47-118`. UI-страницы в задаче не указано (нет фронт-компонента) [ФАКТ].

### Бизнес-логика
- Реализует GDPR «right to erasure»: PII перезаписывается необратимыми токенами (`anon_<sha256[:12]>`), а не удаляется построчно — сохраняются связи в графе расследований (`gdpr.py:1-9,42-44`).
- Используется по запросу субъекта данных.

### Пошаговый сценарий
1. admin шлёт `{"subject": "<email/username/wallet/...>", "reason": "..."}` (`DeleteIn`, `gdpr.py:37-39`).
2. `require_role("admin")` пропускает admin или синтетического админа (AUTH off) (`gdpr.py:51`, `security/auth.py:257-274`).
3. Пустой subject → `{"status":"error","reason":"subject is required"}` (`gdpr.py:53-55`).
4. `token = _anon_token(subject)` (`gdpr.py:57`).
5. Каскад в одной транзакции (`gdpr.py:60-100`):
   - `Entity.value == subject` → `value=token`, `notes="[redacted: GDPR erasure]"` (`gdpr.py:62-66`).
   - `Account.username==subject OR display_name==subject` → username/display=token, bio redacted (`gdpr.py:69-78`).
   - `Comment.author==subject` → author=token, body через `mask_pii` (`gdpr.py:81-85`).
   - `User.email==subject` → email=`<token>@redacted.invalid`, пароль очищен, `is_active=False` (`gdpr.py:88-96`).
   - `db.commit()`; ошибка → rollback + `{"status":"error", ...}` (никогда не 500) (`gdpr.py:101-104`).
6. write_audit GDPR_DELETE с `subject_token`, `affected`, `reason` (`gdpr.py:106-112`) + middleware.
7. Ответ `{status:"ok", subject_token, anonymized:{...}, completed_at}` (`gdpr.py:113-118`).

### Техническая реализация
- API: `POST /api/gdpr/delete`.
- Тело: `{"subject": str, "reason": str="data-subject erasure request"}`.
- Ответ: `{"status":"ok","subject_token":"anon_xxx","anonymized":{"entities","accounts","comments","users"},"completed_at": iso}`.
- Валидации: Pydantic `DeleteIn` (subject обязателен по типу, но пустая строка валидна → ручная проверка); сравнение по точному равенству значений (exact match, не LIKE).
- Бизнес-правила: необратимость (хеш), сохранение строк (нет DELETE), деактивация учётки.
- Таблицы/модели: `entities`(`models.py:153`), `accounts`(`models.py:24`), `comments`(`models.py:250`), `users`(`security/models.py:25`). Поля подтверждены grep'ом (value/username/display_name/bio/author/hashed_password).
- События: write_audit GDPR_DELETE + middleware POST.
- Интеграции: `mask_pii` (`security/pii.py:74-86`), `_anon_token` (sha256).

### Sequence Diagram
admin -> POST `/api/gdpr/delete` -> `require_role("admin")` -> `_anon_token` -> UPDATE entities -> UPDATE accounts -> UPDATE comments -> UPDATE users(deactivate) -> commit -> write_audit(GDPR_DELETE) -> `{status:ok, anonymized}`.

### Состояния
- Начальное: PII субъекта присутствует в таблицах.
- Промежуточные: пообъектная перезапись в транзакции.
- Конечное: PII заменена токенами/масками, учётка деактивирована; при сбое — полный rollback (атомарно).

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| `{"status":"error","reason":"subject is required"}` (200) | Пустой subject | `gdpr.py:55` | Передать subject |
| `{"status":"error","reason":"erasure failed: ..."}` (200) | Сбой БД | rollback, без 500 (`gdpr.py:101-104`) | Повторить |
| 403 Forbidden | Не admin (AUTH on) | `require_role` (`security/auth.py:269-272`) | Войти как admin |
| 401 | AUTH on, нет токена | `get_current_user` | Войти |
| user scrub пропущен | Импорт/ошибка User | `logger.debug`, продолжает (`gdpr.py:97-98`) | — |

### Права доступа
- Только `admin`; при `AUTH_ENABLED=false` — синтетический admin (любой запрос проходит). В single-tenant это by design (`gdpr.py:11-13`).

### Edge Cases
- Субъект отсутствует → все счётчики 0, `status:ok` (идемпотентно-безопасно).
- Точное совпадение: при разных регистрах/вариантах username субъект может быть не найден (exact match, без нормализации).
- Дубликаты субъекта (несколько entities/comments) → все обработаны.
- Повторный delete того же subject → 0 затронуто (значения уже = token).
- Конкурентные delete/export по одному субъекту → возможна гонка (export может прочитать частично обезличенные данные).
- Необратимость: после anonymize восстановить исходное значение нельзя (только по audit-журналу хранится `subject_token`, не исходник).

### Пример
POST `/api/gdpr/delete` `{"subject":"john@bad.com","reason":"DSAR-2026-14"}` → `token=anon_a1b2c3d4e5f6` → ответ `{"status":"ok","subject_token":"anon_a1b2c3d4e5f6","anonymized":{"entities":1,"accounts":0,"comments":3,"users":1},"completed_at":"2026-06-18T..."}`; в `audit_logs` строка GDPR_DELETE с reason.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Отправка subject/reason | require_role admin | Доступ разрешён |
| 2 | — | _anon_token | Токен сгенерирован |
| 3 | — | UPDATE entities/accounts/comments/users | PII обезличена |
| 4 | — | commit + write_audit | Журнал + ответ |

---

## 7. GET /gdpr/export — право на переносимость данных

### Общая информация
- Название: Экспорт данных субъекта (data portability).
- Назначение: собрать портируемый набор всего, что хранится о субъекте, с маскированием PII в свободном тексте.
- Для кого: только `admin` (`require_role("admin")`, `gdpr.py:125`).
- Где: endpoint `gdpr.py:121-190`. UI в задаче не указано.

### Бизнес-логика
- Реализует GDPR «right to data portability»: машиночитаемый bundle по субъекту.
- PII в свободных полях маскируется (`mask_pii`/`scrub`), но идентификаторы (id, type, platform) сохраняются для полноты.

### Пошаговый сценарий
1. admin: `GET /gdpr/export?subject=<...>` (`Query(...)`, `gdpr.py:123`).
2. `require_role("admin")`; пустой subject → `{"status":"error","reason":"subject query param is required"}` (`gdpr.py:127-129`).
3. Сбор (без транзакции, только чтение) (`gdpr.py:131-178`):
   - entities (через `scrub`, `gdpr.py:133-137`).
   - accounts (через `scrub`, `gdpr.py:139-157`).
   - comments (body через `mask_pii`, `gdpr.py:159-163`).
   - users (email через `mask_pii`, `gdpr.py:165-175`); ошибки гасятся → `users:[]`.
   - сбой любого блока → `{"status":"error","reason":"export failed: ..."}` (не 500) (`gdpr.py:176-178`).
4. `counts`, `generated_at` (`gdpr.py:180-181`).
5. write_audit GDPR_EXPORT с `counts` (`gdpr.py:183-189`). [ФАКТ] Это GET — `AuditMiddleware` его НЕ логирует (только мутирующие), поэтому явный `write_audit` здесь критичен для аудита экспорта.
6. Ответ `{"status":"ok","bundle":{...}}`.

### Техническая реализация
- API: `GET /api/gdpr/export?subject=<str>`.
- Тело: нет (query param `subject`).
- Ответ: `{"status":"ok","bundle":{"subject": masked, "records":{entities,accounts,comments,users}, "counts":{...}, "generated_at": iso}}`.
- Валидации: `Query(...)` обязателен; пустая строка → ручная ошибка.
- Бизнес-правила: маскирование PII (`subject` тоже маскируется, `gdpr.py:131`), сохранение служебных id.
- Таблицы: entities/accounts/comments/users (чтение).
- События: write_audit GDPR_EXPORT (middleware GET не пишет).
- Интеграции: `mask_pii`, `scrub` (`security/pii.py`).

### Sequence Diagram
admin -> GET `/api/gdpr/export?subject=...` -> `require_role("admin")` -> SELECT entities/accounts/comments/users -> `scrub`/`mask_pii` -> counts/generated_at -> write_audit(GDPR_EXPORT) -> `{status:ok, bundle}`.

### Состояния
- Начальное: данные субъекта в БД.
- Конечное: возвращён маскированный bundle (read-only, состояние БД не меняется).

### Ошибки
| Ошибка | Причина | Реакция | Исправление (HTTP) |
|---|---|---|---|
| `{"status":"error","reason":"subject query param is required"}` (200) | Пустой subject | `gdpr.py:129` | Передать subject |
| `{"status":"error","reason":"export failed: ..."}` (200) | Сбой БД | без 500 (`gdpr.py:176-178`) | Повторить |
| 403 | Не admin (AUTH on) | require_role | Войти как admin |
| 401 | AUTH on, нет токена | get_current_user | Войти |
| users:[] | Ошибка импорта/запроса User | gracefully пусто (`gdpr.py:173-175`) | — |

### Права доступа
- Только `admin`; AUTH off → синтетический admin.

### Edge Cases
- Субъект отсутствует → пустые массивы, `counts` нули, `status:ok`.
- Маскирование может «съесть» полезные данные (например username, похожий на телефон/кошелёк, будет замаскирован в свободных полях).
- Точное совпадение subject (exact match) — варианты регистра не попадут.
- Конкурентность с `/gdpr/delete` — export может вернуть уже частично обезличенные значения.
- Большой объём comments → потенциально тяжёлый ответ (нет пагинации) [ПРЕДПОЛОЖЕНИЕ].

### Пример
GET `/api/gdpr/export?subject=john@bad.com` → `{"status":"ok","bundle":{"subject":"j***@bad.com","records":{"entities":[...],"accounts":[],"comments":[{"id":12,"case_id":3,"body":"перевёл на ****-****-****-4321"}],"users":[{"id":9,"email":"j***@bad.com","role":"viewer","is_active":true}]},"counts":{"entities":1,"accounts":0,"comments":1,"users":1},"generated_at":"2026-06-18T..."}}`; audit GDPR_EXPORT с counts.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | GET с subject | require_role admin | Доступ разрешён |
| 2 | — | SELECT 4 таблиц + маскирование | Собран bundle |
| 3 | — | counts/generated_at + write_audit | Журнал GDPR_EXPORT |
| 4 | — | Ответ | Портируемый набор |

---

## 8. Служебный слой: AuditMiddleware + write_audit (фоновая запись аудита)

### Общая информация
- Название: Аудит мутирующих запросов.
- Назначение: фиксировать кто/что/где/с какого IP/с каким статусом для всех POST/PUT/PATCH/DELETE.
- Где: `backend/app/security/audit.py:33-122`; подключение `main.py:207-209`.

### Бизнес-логика
- Сквозной журнал действий (compliance, расследование инцидентов). Дополняет явные `write_audit` в auth/gdpr.

### Пошаговый сценарий
1. Любой запрос проходит через `AuditMiddleware.dispatch`; ответ формируется, затем если метод мутирующий — пишется строка (`audit.py:103-118`).
2. Актор: из bearer-токена через `decode_token().sub`, иначе `"anonymous"` (`audit.py:83-97`).
3. IP: из `X-Forwarded-For` (первый) или `request.client.host` (`audit.py:24-30`).
4. `write_audit` создаёт `AuditLog` (своя короткоживущая сессия или переданная) и коммитит best-effort; любые ошибки гасятся (`audit.py:33-80`).

### Техническая реализация
- Модель `audit_logs`: `actor`(index), `action`(index), `resource`, `ip`, `detail`(JSON), `created_at`(index) (`security/models.py:36-45`).
- detail middleware: `{status_code, query}` (`audit.py:114-117`).
- Никогда не бросает в caller (`audit.py:67-74`).

### Состояния
- Начальное: запрос в обработке.
- Конечное: строка в `audit_logs` (или тихий пропуск при сбое).

### Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| Тихий пропуск записи | Сбой БД/импорта модели | `logger.warning`, возврат False, rollback (`audit.py:67-74`) | Проверить БД/схему |
| actor=anonymous | Нет/битый bearer | Деградация на anonymous (`audit.py:87,97`) | — |

### Права доступа / Edge Cases
- Не зависит от ролей; пишет для всех мутирующих запросов. GET-запросы (включая `/gdpr/export`) не логируются middleware — поэтому export логируется явно.
- Edge: двойной аудит для auth/gdpr (явный write_audit + middleware) — два разных action (бизнес-action vs HTTP-метод).
- При выключенном AUTH actor мутаций = "anonymous" (нет bearer), кроме явных write_audit, где actor=email.

### Таблица
| Этап | Действие | Обработка | Результат |
|---|---|---|---|
| 1 | Любой POST/PUT/PATCH/DELETE | Формирование ответа | Ответ готов |
| 2 | — | resolve actor/IP | Метаданные |
| 3 | — | INSERT audit_logs | Строка журнала |

---

## 9. Служебный слой: Rate limiting (slowapi)

### Общая информация
- Название: Ограничение частоты запросов.
- Назначение: защита от перебора (login/register) и DoS.
- Где: `backend/app/security/ratelimit.py:25-75`; подключение `main.py:200-202`.

### Бизнес-логика и реализация
- [ФАКТ] Лимитер строится при импорте; при отсутствии `slowapi` → `None`, всё no-op, capability `disabled` (`ratelimit.py:27-28,52`).
- Хранилище: Redis при заданном `REDIS_URL`, иначе in-memory (`ratelimit.py:34-43`).
- Ключ: `get_remote_address` (по IP) (`ratelimit.py:32,35`).
- Дефолтный лимит `120/minute`; для auth предусмотрен `AUTH_LIMIT="20/minute"` (`ratelimit.py:21-22`). [ФАКТ/ПРЕДПОЛОЖЕНИЕ] `AUTH_LIMIT` объявлен, но в `auth.py` декораторов `@limiter.limit(AUTH_LIMIT)` нет — применяется только глобальный `DEFAULT_LIMIT` через `SlowAPIMiddleware`. То есть более строгий лимит на login/register фактически НЕ навешан (объявлен, но не использован).
- `register_rate_limiting` навешивает `app.state.limiter`, обработчик `RateLimitExceeded` и middleware (`ratelimit.py:55-74`).

### Состояния / Ошибки
| Ошибка | Причина | Реакция | Исправление |
|---|---|---|---|
| 429 Too Many Requests | Превышен `DEFAULT_LIMIT` (если slowapi установлен) | `_rate_limit_exceeded_handler` (`ratelimit.py:64,69`) | Снизить частоту |
| Лимитирование выключено | Нет slowapi | no-op, app работает без троттлинга (`ratelimit.py:61-62`) | Установить slowapi |

### Права доступа / Edge Cases
- Ключ по IP: за общим NAT/прокси несколько пользователей делят лимит. `X-Forwarded-For` напрямую slowapi не учитывает (использует `get_remote_address`), поэтому за реверс-прокси без trusted-конфигурации все будут видеться как один IP [ПРЕДПОЛОЖЕНИЕ].
- In-memory storage не делится между воркерами (без Redis) — лимит на воркер.
- Деградация: init-ошибка тоже → `disabled` (`ratelimit.py:45-48`).

---

## Сводная таблица функционалов домена

| Endpoint/компонент | Метод+путь | Защита | Аудит | Capability-gating |
|---|---|---|---|---|
| Регистрация | POST `/api/auth/register` | Нет (публичный!) | REGISTER + MW | passlib→sha256 фолбэк |
| Логин | POST `/api/auth/login` | Публичный | LOGIN + MW | jose обязателен (иначе disabled); passlib фолбэк |
| Refresh | POST `/api/auth/refresh` | Владение refresh | REFRESH + MW | jose обязателен |
| Me | GET `/api/auth/me` | get_current_user (AUTH off→admin) | — (GET) | AUTH_ENABLED |
| Seed-admin | POST `/api/auth/seed-admin` | Нет (публичный!) | SEED_ADMIN + MW | env ADMIN_* |
| GDPR delete | POST `/api/gdpr/delete` | admin (AUTH off→admin) | GDPR_DELETE + MW | — (чистый re/SQL) |
| GDPR export | GET `/api/gdpr/export` | admin | GDPR_EXPORT (явно, MW не пишет GET) | — |
| AuditMiddleware | все мутирующие | — | да | всегда (best-effort) |
| Rate limit | глобально | — | — | slowapi (иначе no-op), Redis опц. |

### Ключевые наблюдения (для архитектора)
- [ФАКТ] `POST /auth/register` и `POST /auth/seed-admin` не имеют `require_role` — при `AUTH_ENABLED=true` это позволяет неаутентифицированному создать пользователя/админа любой роли (`auth.py:121,201`). Рекомендуется защитить register `require_role("admin")` и ограничить seed-admin (например, разрешать только когда в `users` ещё нет ни одного admin).
- [ФАКТ] `AUTH_LIMIT="20/minute"` объявлен, но не применён к login/register — отсутствует адресная защита от brute-force (`ratelimit.py:22`).
- [ПРЕДПОЛОЖЕНИЕ] Гонка в `/auth/refresh` (нет атомарного `UPDATE ... WHERE revoked=false`) допускает двойную выдачу при одновременном использовании одного refresh.
- [ФАКТ] sha256-фолбэк хеширования (`security/auth.py:84-93`) использует `JWT_SECRET` как соль и одинаков для всех — слабее bcrypt; приемлемо только для dev/base-image.
- [ФАКТ] `JWT_SECRET` по умолчанию `"dev-insecure-change-me"` (`security/auth.py:49`) — обязателен к переопределению в проде.

Релевантные файлы: `/var/www/ai-media-watch/backend/app/routers/auth.py`, `/var/www/ai-media-watch/backend/app/routers/gdpr.py`, `/var/www/ai-media-watch/backend/app/security/auth.py`, `/var/www/ai-media-watch/backend/app/security/ratelimit.py`, `/var/www/ai-media-watch/backend/app/security/audit.py`, `/var/www/ai-media-watch/backend/app/security/models.py`, `/var/www/ai-media-watch/backend/app/security/pii.py`, `/var/www/ai-media-watch/backend/app/security/__init__.py`, `/var/www/ai-media-watch/backend/app/main.py`, `/var/www/ai-media-watch/frontend/app/login/page.tsx`, `/var/www/ai-media-watch/frontend/app/users/page.tsx`, `/var/www/ai-media-watch/frontend/components/auth-menu.tsx`, `/var/www/ai-media-watch/frontend/lib/api.ts`.


---

# Сводные матрицы и карты

## 1. Полный реестр функционалов

| # | Функционал | Домен | Тип | Endpoint/Расположение | Роль | Назначение |
|---|---|---|---|---|---|---|
| 1 | Список аккаунтов | Аккаунты | endpoint | GET /accounts | viewer+ | Перечень отслеживаемых аккаунтов |
| 2 | Карточка аккаунта | Аккаунты | endpoint | GET /accounts/{id} | viewer+ | Детали аккаунта |
| 3 | Статистика системы | Админ | endpoint | GET /admin/stats | admin | Сводные метрики |
| 4 | Переинициализация данных | Админ | endpoint | POST /admin/reseed | admin | Перезаполнение демоданных (seed.py) |
| 5 | Синхронизация графа | Админ | endpoint | POST /admin/sync-graph | admin | Выгрузка кейсов/сущностей в Neo4j |
| 6 | AI-следователь | AI | endpoint | POST /ai/investigator | analyst+ | LLM-расследование (ai_intel.py) |
| 7 | Executive summary | AI | endpoint | GET /ai/executive-summary/{id} | analyst+ | Резюме кейса для руководства |
| 8 | Прогноз | AI | endpoint | GET /ai/forecast/{id} | analyst+ | Прогноз развития кейса |
| 9 | AI-аналитик | Аналитик | endpoint | POST /ai/analyst | analyst+ | Диалоговый анализ |
| 10 | Подсказки аналитика | Аналитик | endpoint | GET /ai/analyst/suggestions | analyst+ | Рекомендованные действия |
| 11 | Аналитика | Аналитика | endpoint | GET /analytics | viewer+ | Агрегаты/тренды |
| 12 | Статус ASR | Восприятие | endpoint | GET /asr/status | viewer+ | Состояние faster-whisper |
| 13 | Транскрибация | Восприятие | endpoint | POST /asr/transcribe | analyst+ | Аудио→текст |
| 14 | Регистрация | Auth | endpoint | POST /auth/register | — | Создание пользователя |
| 15 | Вход | Auth | endpoint | POST /auth/login | — | Выдача JWT |
| 16 | Обновление токена | Auth | endpoint | POST /auth/refresh | — | refresh_tokens |
| 17 | Seed-admin | Auth | endpoint | POST /auth/seed-admin | — | Первичный админ |
| 18 | Текущий пользователь | Auth | endpoint | GET /auth/me | любой | Профиль [ФАКТ: get_current_user] |
| 19 | Пакетный ввод | Ручной ввод | endpoint | POST /manual/batch | analyst+ | Массовый прогон через pipeline |
| 20 | Список кампаний | Кампании | endpoint | GET /campaigns | viewer+ | Перечень кампаний |
| 21 | Карточка кампании | Кампании | endpoint | GET /campaigns/{id} | viewer+ | Детали кампании |
| 22 | Анализ манипуляций | Case Intel | endpoint | GET /cases/{id}/manipulation | analyst+ | Манипулятивные приёмы |
| 23 | Анализ комментариев | Case Intel | endpoint | GET /cases/{id}/comments-analysis | analyst+ | Тональность/боты |
| 24 | Оценка ущерба | Case Intel | endpoint | GET /cases/{id}/damage | analyst+ | Потенциальный ущерб |
| 25 | Таймлайн схемы | Case Intel | endpoint | GET /cases/{id}/scheme-timeline | analyst+ | Хронология схемы |
| 26 | Список кейсов | Кейсы | endpoint | GET /cases | viewer+ | Реестр кейсов |
| 27 | Фасеты кейсов | Кейсы | endpoint | GET /cases/facets | viewer+ | Фильтры/агрегаты |
| 28 | Экспорт кейсов CSV | Кейсы | endpoint | GET /cases/export.csv | viewer+ | Выгрузка |
| 29 | Карточка кейса | Кейсы | endpoint | GET /cases/{id} | viewer+ | Детали кейса |
| 30 | Смена статуса | Кейсы | endpoint | PATCH /cases/{id}/status | analyst+ | Изменение статуса |
| 31 | Классификация | Классификация | endpoint | POST /ai/classify | analyst+ | Категоризация текста |
| 32 | Перевод кейса | Классификация | endpoint | POST /cases/{id}/translate | analyst+ | Перевод материала |
| 33 | Запуск YouTube-коллектора | Сбор | endpoint | POST /collectors/youtube/run | analyst+ | Сбор YouTube |
| 34 | Запуск Telegram-коллектора | Сбор | endpoint | POST /collectors/telegram/run | analyst+ | Сбор Telegram |
| 35 | Запуск Instagram-коллектора | Сбор | endpoint | POST /collectors/instagram/run | analyst+ | Сбор Instagram |
| 36 | Запуск TikTok-коллектора | Сбор | endpoint | POST /collectors/tiktok/run | analyst+ | Сбор TikTok |
| 37 | Сбор по аккаунту | Сбор | endpoint | POST /collectors/account/{id}/collect | analyst+ | Адресный сбор |
| 38 | Статус коллекторов | Сбор | endpoint | GET /collectors/status | viewer+ | Состояние/capability |
| 39 | Сырой payload | Сбор | endpoint | GET /collectors/raw/{id} | analyst+ | raw_payloads |
| 40 | Комментарии кейса | Комментарии | endpoint | GET/POST /cases/{id}/comments | viewer+/analyst+ | Чтение/добавление |
| 41 | Проверка лицензии | Compliance | endpoint | GET /cases/{id}/license-check | analyst+ | Лицензионная проверка |
| 42 | Жалоба | Compliance | endpoint | POST /cases/{id}/complaint | analyst+ | Формирование жалобы |
| 43 | Copilot | Copilot | endpoint | POST /copilot | analyst+ | RAG-ассистент (copilot_rag.py) |
| 44 | Copilot v2 | Copilot | endpoint | POST /copilot/v2 | analyst+ | Расширенный RAG |
| 45 | Статус Copilot v2 | Copilot | endpoint | GET /copilot/v2/status | viewer+ | Готовность/режим |
| 46 | Дашборд | Дашборд | endpoint | GET /dashboard | viewer+ | Сводка KPI |
| 47 | Список дайджестов | Дайджесты | endpoint | GET /digests | viewer+ | Перечень дайджестов |
| 48 | Карточка дайджеста | Дайджесты | endpoint | GET /digests/{id} | viewer+ | Содержимое |
| 49 | Запуск дайджеста | Дайджесты | endpoint | POST /digests/run | admin | generate_digest |
| 50 | Тест уведомлений | Дайджесты | endpoint | POST /notify/test | admin | Проверка SMTP/webhook |
| 51 | Статус уведомлений | Дайджесты | endpoint | GET /notify/status | viewer+ | Конфиг notify |
| 52 | Дубликаты кейса | Дубликаты | endpoint | GET /cases/{id}/duplicates | analyst+ | phash/похожесть |
| 53 | Операторы | Дубликаты | endpoint | GET /operators | viewer+ | Реестр операторов сети |
| 54 | Обновить обогащение | Обогащение | endpoint | POST /enrichment/{id}/refresh | analyst+ | enrichment_history |
| 55 | Данные обогащения | Обогащение | endpoint | GET /enrichment/{id} | viewer+ | Гео/whois/телефон |
| 56 | Список сущностей | Сущности | endpoint | GET /entities | viewer+ | Реестр сущностей |
| 57 | Карточка сущности | Сущности | endpoint | GET /entities/{id} | viewer+ | Детали сущности |
| 58 | Бандл-экспорт | Экспорт | endpoint | GET /cases/{id}/bundle.zip | analyst+ | Полный пакет кейса |
| 59 | Поиск по лицам | Лица | endpoint | POST /faces/search | analyst+ | InsightFace |
| 60 | GDPR-удаление | GDPR | endpoint | POST /gdpr/delete | admin [ФАКТ require_role] | Удаление ПДн |
| 61 | GDPR-экспорт | GDPR | endpoint | GET /gdpr/export | admin [ФАКТ require_role] | Выгрузка ПДн |
| 62 | Гео-сводка | Гео | endpoint | GET /geo | viewer+ | Карта/гео-агрегаты |
| 63 | Гео-резолв | Гео | endpoint | POST /geo/resolve | analyst+ | IP/домен/телефон→гео |
| 64 | Гео-capability | Гео | endpoint | GET /geo/capability | viewer+ | Доступность GeoIP |
| 65 | Граф | Граф | endpoint | GET /graph | viewer+ | Граф связей |
| 66 | Кратчайший путь | Граф | endpoint | GET /graph/shortest-path | analyst+ | Путь между узлами |
| 67 | Сообщества | Граф | endpoint | GET /graph/communities | analyst+ | Кластеризация |
| 68 | Центральность | Граф | endpoint | GET /graph/centrality | analyst+ | Ключевые узлы |
| 69 | Кластеры | Граф | endpoint | GET /graph/clusters | analyst+ | Группировка |
| 70 | Перестроение графа | Граф | endpoint | POST /graph/rebuild | admin | Neo4j rebuild |
| 71 | Источники | Ingest | endpoint | GET /sources | viewer+ | Реестр источников |
| 72 | Тоггл источника | Ingest | endpoint | POST /sources/{id}/toggle | analyst+ | Вкл/выкл |
| 73 | Запуск ingest | Ingest | endpoint | POST /ingest/run | analyst+ | ingestion.collect |
| 74 | Лента активности | Ingest | endpoint | GET /activity | viewer+ | activity_events |
| 75 | Авто-сети | Intel Ops | endpoint | GET /networks/auto | analyst+ | Автодетекция сетей |
| 76 | Экспорт IOC | Intel Ops | endpoint | GET /export/iocs.{csv,json,stix} | analyst+ | Индикаторы |
| 77 | Импорт вотчлистов | Intel Ops | endpoint | POST /watchlists/import | analyst+ | Массовая загрузка |
| 78 | Мониторы | Intel Ops | endpoint | GET/POST/DELETE /monitors | analyst+ | entity_monitors |
| 79 | Очередь обучения | Learning | endpoint | GET /learning/queue | analyst+ | Кандидаты на разметку |
| 80 | Объяснение кейса | Learning | endpoint | GET /cases/{id}/explain | analyst+ | Объяснимость риска |
| 81 | Калибровка риска | Learning | endpoint | GET /risk/calibration | analyst+ | Калибровочная кривая |
| 82 | Ручной аккаунт | Ручной ввод | endpoint | POST /manual/account | analyst+ | Создание аккаунта |
| 83 | Ручной пост | Ручной ввод | endpoint | POST /manual/post | analyst+ | Прогон поста через pipeline [ФАКТ] |
| 84 | Загрузка медиа | Медиа | endpoint | POST /media/upload | analyst+ | Файл→анализ |
| 85 | Статус NER | NER | endpoint | GET /ner/status | viewer+ | spaCy/Anthropic |
| 86 | Извлечение сущностей | NER | endpoint | POST /ner/extract | analyst+ | Текст→сущности |
| 87 | Список сетей | Сети | endpoint | GET /networks | viewer+ | Реестр сетей |
| 88 | Карточка сети | Сети | endpoint | GET /networks/{id} | viewer+ | Детали сети |
| 89 | Паттерны | Паттерны | endpoint | GET /patterns | viewer+ | Шаблоны угроз (patterns.py) |
| 90 | PDF-отчёт | Отчёты | endpoint | GET /reports/{id}.pdf | analyst+ | Отчёт по кейсу |
| 91 | Очередь ревью | Review | endpoint | GET /queue | analyst+ | Триаж |
| 92 | Ревью кейса | Review | endpoint | POST /cases/{id}/review | analyst+ | Вердикт |
| 93 | Массовое ревью | Review | endpoint | POST /cases/bulk-review | analyst+ | Пакетный вердикт |
| 94 | Активность кейса | Review | endpoint | GET /cases/{id}/activity | viewer+ | История |
| 95 | Инфо о модели риска | Risk | endpoint | GET /risk/model-info | viewer+ | Метаданные модели |
| 96 | Обучение модели | Risk | endpoint | POST /risk/train | admin | ml/ обучение |
| 97 | Скоринг кейса | Risk | endpoint | POST /risk/score/{id} | analyst+ | risk_scores |
| 98 | История риска | Risk | endpoint | GET /risk/history/{id} | viewer+ | Динамика |
| 99 | Правила (CRUD) | Rules | endpoint | GET/POST /rules, POST /rules/{id}/toggle, DELETE /rules/{id} | analyst+/admin | alert_rules |
| 100 | Прогон правил | Rules | endpoint | POST /rules/evaluate | analyst+ | Проверка кейсов |
| 101 | Веса риска | Rules | endpoint | GET/POST /system/risk-weights | admin | Настройка весов |
| 102 | Аудит | Rules | endpoint | GET /audit | admin | audit_logs |
| 103 | Похожие кейсы | Similar | endpoint | GET /cases/{id}/similar | analyst+ | Эмбеддинги [ФАКТ] |
| 104 | Перестроение эмбеддингов | Similar | endpoint | POST /similar/rebuild | admin | case_embeddings [ФАКТ] |
| 105 | SSE-поток | Stream | endpoint | GET /stream | viewer+ | Реалтайм-события |
| 106 | Health | System | endpoint | GET /system/health | любой | Здоровье |
| 107 | LLM-usage | System | endpoint | GET /system/llm-usage | admin | llm_budget |
| 108 | Capabilities | System | endpoint | GET /system/capabilities | viewer+ | Реестр режимов |
| 109 | Чтение конфига | System | endpoint | GET /system/config | admin | app_settings |
| 110 | Запись конфига | System | endpoint | POST /system/config | admin | Изменение настроек |
| 111 | Угрозы | Threats | endpoint | GET /threats | viewer+ | Лента угроз |
| 112 | Список видео | Videos | endpoint | GET /videos | viewer+ | Реестр видео |
| 113 | Переанализ видео | Videos | endpoint | POST /videos/{id}/reanalyze | analyst+ | Перезапуск pipeline |
| 114 | Вотчлисты (CRUD) | Watchlists | endpoint | GET/POST /watchlists, POST /watchlists/{id}/toggle, DELETE /watchlists/{id} | analyst+ | watchlists |
| 115 | Алерты | Watchlists | endpoint | GET /alerts, POST /alerts/{id}/read, POST /alerts/read-all | analyst+ | alerts |
| 116 | Workflow кейса | Workflow | endpoint | GET /cases/{id}/workflow | analyst+ | Этапы расследования [ФАКТ] |
| 117 | Действие workflow | Workflow | endpoint | POST /cases/{id}/action | analyst+ | confirm/escalate/watchlist/monitor/report/complaint/resolve [ФАКТ] |
| 118 | Фоновая задача анализа | Задачи | задача | app.tasks.analyze_video | служба | Анализ видео |
| 119 | Автосбор | Задачи | задача | app.tasks.collect_videos (beat) | служба | Периодический сбор |
| 120 | Ping | Задачи | задача | app.tasks.ping | служба | Хелсчек воркера |
| 121 | Генерация дайджеста | Задачи | задача | app.tasks_digest.generate_digest (beat daily) | служба | Суточный дайджест [ФАКТ] |
| 122 | Скан и уведомление | Задачи | задача | app.tasks_digest.scan_and_notify (beat 300s) | служба | Критические алерты [ФАКТ] |
| 123–151 | Страницы UI (29) | Frontend | страница | /, /accounts, /accounts/[id], /analytics, /audit, /board, /campaigns, /campaigns/[id], /cases/[id], /collection, /copilot, /digests, /entities, /entities/[id], /geo, /graph, /investigations, /learning, /login, /manual, /operators, /ops, /patterns, /queue, /rules, /settings, /threats, /users, /watchlists | по странице | Интерфейсы доменов [ФАКТ: 29 page.tsx] |

## 2. Карта зависимостей между функционалами

[ФАКТ — подтверждено в `ingestion.py`, `pipeline.py`, `workflow.py`, `tasks_digest.py`]

```
# Сквозной конвейер сбора
collect_videos(beat) / POST /ingest/run / POST /collectors/*/run
  -> ingestion.collect()
      -> collectors/{youtube,telegram,instagram,tiktok}.py (сбор сырья -> raw_payloads, collected_videos)
      -> pipeline.analyze(video)                       (анализ материала)
            -> providers/asr (transcribe)              -> transcripts
            -> providers/ocr (run_ocr)                 -> ocr_results
            -> providers/vision+detection (detect)     -> detections
            -> providers/faces                         -> faces
            -> pipeline.extract_entities -> providers/ner -> entities, case_entities
            -> risk_engine.score_case()                -> risk_score/breakdown
      -> создание Case + Video                          -> cases, videos
      -> alerting.evaluate(case)                        -> alerts (по watchlists/alert_rules)
            -> ActivityEvent(kind="alert")             -> activity_events
      -> source.flagged++                               -> sources

# Граф и сети
POST /admin/sync-graph, POST /graph/rebuild
  -> graph_builder/neo4j_client (cases+entities+relations -> Neo4j)
GET /graph/* (shortest-path|communities|centrality|clusters) -> graph_intel.py -> Neo4j/in-memory
GET /networks, /networks/auto -> intel_ops/intel_metrics (кластеризация сущностей)

# Уведомления и дайджесты
scan_and_notify(beat 300s) -> alerts(новые, risk>=notify_min_risk) -> notify.notify_all (SMTP/webhook)
                            -> app_settings (отметка отправленного, _mark_notified) [ФАКТ]
generate_digest(beat daily) -> _collect_stats(activity/alerts) -> LLM body|fallback -> digests [ФАКТ]
POST /digests/run -> generate_digest;  POST /notify/test -> notify

# Ручной ввод и медиа
POST /manual/post -> pipeline.analyze (+ openai_llm.assess коррекция риска) -> Case [ФАКТ]
POST /manual/account -> accounts;  POST /manual/batch -> цикл analyze
POST /media/upload -> media pipeline (asr/ocr/phash) -> media_hashes -> assess
POST /videos/{id}/reanalyze -> pipeline.analyze (повторно)

# Workflow действия (POST /cases/{id}/action) [ФАКТ]
action=confirm/escalate/dismiss -> cases.analyst_verdict/status + ActivityEvent
action=watchlist_entities       -> Watchlist(term=entity.value) для сущностей кейса
action=monitor_entities         -> EntityMonitor (entity_monitors) для сущностей
action=report                   -> ссылка на GET /reports/{id}.pdf
action=complaint_platform|regulator -> ссылка на POST /cases/{id}/complaint
action=resolve                  -> cases.status="closed"
  (workflow строится из: status, analyst_verdict, наличия watchlist по сущностям) [ФАКТ]

# Семантика и похожесть
POST /similar/rebuild -> intel_embeddings.build_embeddings -> openai_llm.embed|heuristic -> case_embeddings [ФАКТ]
GET /cases/{id}/similar -> intel_embeddings.similar_cases (косинус, фолбэк-эвристика) [ФАКТ]
GET /cases/{id}/duplicates -> phash/media_hashes
Copilot / copilot/v2 -> copilot_rag (RAG поверх cases/entities + эмбеддинги)

# Capability-gating (сквозной)
все провайдеры (llm, asr, ocr, vision, faces, ner, geo, neo4j) -> capabilities.record(mode=real|fallback|disabled)
GET /system/capabilities, /collectors/status, /geo/capability, /asr/status, /ner/status,
/copilot/v2/status — читают зарегистрированные режимы [ФАКТ: capabilities.py]
```

## 3. Пользовательские сценарии (роль analyst)

Сценарий A — Триаж очереди
1. Открыть `/queue` -> GET /queue (кейсы по риску/статусу new).
2. Выбрать кейс -> GET /cases/{id}, GET /cases/{id}/activity.
3. Просмотреть объяснение риска -> GET /cases/{id}/explain.
4. Быстрый вердикт массово -> POST /cases/bulk-review; либо одиночно POST /cases/{id}/review.
5. Изменить статус -> PATCH /cases/{id}/status.

Сценарий B — Расследование кейса через рабочий процесс [ФАКТ workflow.py]
1. `/investigations` или `/cases/[id]` -> GET /cases/{id}/workflow (этапы и next_actions).
2. Углублённый анализ: GET /cases/{id}/manipulation, /comments-analysis, /damage, /scheme-timeline.
3. AI: POST /ai/investigator, GET /ai/executive-summary/{id}, GET /ai/forecast/{id}.
4. Связи: GET /graph + /graph/shortest-path|centrality, GET /entities/{id}.
5. Решение: POST /cases/{id}/action (confirm/escalate) -> обновляет verdict/status + activity_events.

Сценарий C — Ручной ввод материала [ФАКТ manual.py]
1. `/manual` -> при необходимости POST /manual/account.
2. POST /manual/post -> прогон через pipeline.analyze (+ LLM-коррекция риска) -> создаётся Case.
3. Проверить результат -> GET /cases/{id}; при потоке — POST /manual/batch.

Сценарий D — Семантический поиск похожих [ФАКТ similar.py]
1. На карточке кейса -> GET /cases/{id}/similar (эмбеддинги/эвристика).
2. Если пусто/устарело — POST /similar/rebuild (admin).
3. Дубликаты медиа -> GET /cases/{id}/duplicates; авто-сети -> GET /networks/auto.

Сценарий E — Эскалация + жалоба [ФАКТ workflow.py]
1. POST /cases/{id}/action {action:"escalate"} -> status=escalated.
2. action:"watchlist_entities" -> сущности в watchlists; action:"monitor_entities" -> entity_monitors.
3. action:"report" -> GET /reports/{id}.pdf; полный пакет -> GET /cases/{id}/bundle.zip.
4. action:"complaint_platform"/"complaint_regulator" -> POST /cases/{id}/complaint (предв. GET /cases/{id}/license-check).

Сценарий F — Постановка на наблюдение и реагирование на алерты
1. `/watchlists` -> POST /watchlists или POST /watchlists/import.
2. Мониторы сущностей -> POST /monitors.
3. Срабатывания -> GET /alerts; чтение -> POST /alerts/{id}/read, POST /alerts/read-all.
4. Реалтайм -> GET /stream (SSE) на `/board`.

## 4. Административные сценарии (роль admin)

A — Источники и автосбор: GET /sources -> POST /sources/{id}/toggle -> POST /ingest/run; периодически работает beat-задача collect_videos; контроль — GET /collectors/status, GET /activity.

B — Reseed и синхронизация графа: POST /admin/reseed (перезаполнение демоданных, seed.py) -> POST /admin/sync-graph / POST /graph/rebuild (выгрузка в Neo4j) -> проверка GET /graph, GET /admin/stats.

C — Правила и веса риска: GET/POST /rules, POST /rules/{id}/toggle, DELETE /rules/{id}; прогон POST /rules/evaluate; настройка GET/POST /system/risk-weights; обучение модели POST /risk/train, контроль GET /risk/model-info, GET /risk/calibration.

D — Пользователи и роли: POST /auth/seed-admin (первичный admin), POST /auth/register, страница `/users`; аудит действий GET /audit (audit_logs). [ПРЕДПОЛОЖЕНИЕ: управление ролями через users-таблицу; явного role-CRUD endpoint в каталоге нет.]

E — GDPR и конфигурация: GET /gdpr/export, POST /gdpr/delete (оба [ФАКТ require_role("admin")]); конфиг GET /system/config -> POST /system/config (app_settings); проверка уведомлений POST /notify/test; бюджет LLM GET /system/llm-usage.

## 5. Интеграционные сценарии

| Интеграция | Что включает | Real-режим | Fallback/disabled | Затрагивает |
|---|---|---|---|---|
| OpenAI | OPENAI_API_KEY | LLM-анализ, embeddings, vision | Детерминированные эвристики, mode=fallback | /ai/*, /copilot, /similar (embeddings), /ai/classify, manual.assess, generate_digest |
| Anthropic | ANTHROPIC_API_KEY | Copilot, NER-fallback | Эвристики/spaCy/regex | /copilot/v2, /ner/extract |
| YouTube Data API | YOUTUBE_API_KEY (+youtube_transcript_api) | Реальный сбор и субтитры | Синтетические видео/транскрипты | POST /collectors/youtube/run, ingest, collect_videos |
| Telegram (telethon) | TELEGRAM_API_ID/HASH/SESSION | Сбор каналов | Моковые посты | POST /collectors/telegram/run |
| Instagram/TikTok | ENABLE_PLAYWRIGHT + cookies/proxy либо Graph/Research API | Скрейпинг/API | Детерминированный мок | POST /collectors/{instagram,tiktok}/run |
| faster-whisper (ASR) | модуль faster-whisper | Аудио→текст | Псевдо-транскрипт (pipeline.transcribe) | /asr/transcribe, pipeline, /asr/status |
| Tesseract/PaddleOCR | модуль OCR | Текст с кадров | Мок OCR (run_ocr) | media pipeline, ocr_results, /asr нет |
| Ultralytics YOLO | ultralytics | Детекция объектов | Мок-объекты (detect_objects) | pipeline, detections |
| InsightFace | insightface | Лицо-эмбеддинги/поиск | disabled/мок | POST /faces/search, faces |
| spaCy (NER) | spacy+модель | Извлечение сущностей | regex (_regex_entities) [ФАКТ] | /ner/extract, pipeline.extract_entities, entities |
| GeoIP2/dnspython/phonenumbers | базы/модули | Резолв IP/домен/телефон | Эвристика | POST /geo/resolve, /geo/capability, enrichment |
| pyzbar (QR) | pyzbar | Декод QR | disabled | media/enrichment |
| imagehash (phash) | imagehash | Перцептивные хэши | детерм. хэш | /cases/{id}/duplicates, media_hashes |
| Neo4j | NEO4J_URI/AUTH | Графовые алгоритмы | In-memory/пусто | /graph/*, /admin/sync-graph, /graph/rebuild |
| Prometheus/OTel/Sentry | env | Метрики/трейсы/ошибки | no-op | observability.py, /system/health |
| SMTP/webhook | SMTP_*/WEBHOOK_URL | Рассылка | Логирование, disabled | notify, scan_and_notify, /notify/test, /digests/run |

## 6. Архитектурная карта системы

```
┌─────────────────────────────────────────────────────────────────────┐
│ FRONTEND — Next.js 15 (29 страниц)                                    │
│ /queue /investigations /cases/[id] /graph /entities /watchlists ...   │
└───────────────┬───────────────────────────────────────────────────────┘
                │ HTTP/JSON, SSE (/stream)
┌───────────────▼───────────────────────────────────────────────────────┐
│ API — FastAPI (54 роутера, main.py)                                    │
│ security middleware: auth (JWT/AUTH_ENABLED), ratelimit, audit, pii    │
│ require_role: [ФАКТ только gdpr.py]; иначе синтетический admin (dev)   │
└───┬───────────────┬───────────────┬───────────────────────┬───────────┘
    │               │               │                       │
┌───▼────────┐ ┌────▼─────────┐ ┌───▼──────────────┐ ┌──────▼──────────┐
│ pipeline.py│ │ risk_engine  │ │ providers/*      │ │ collectors/*    │
│ analyze()  │ │ score_case() │ │ asr ocr vision   │ │ youtube telegram│
│ stages     │ │ weights      │ │ faces ner geo    │ │ instagram tiktok│
│            │ │              │ │ llm phash qr     │ │                 │
│ graph_intel│ │ intel_*      │ │ enrichment/*     │ │ ingestion.collect│
│ copilot_rag│ │ embeddings   │ │ notify alerting  │ │                 │
└───┬────────┘ └────┬─────────┘ └───┬──────────────┘ └──────┬──────────┘
    │               │               │   capabilities.record(real|fallback|disabled)
┌───▼───────────────▼───────────────▼──────────────────────▼───────────┐
│ ДАННЫЕ:  Postgres (29 таблиц, SQLAlchemy)   Neo4j (граф)   Redis      │
└───────────────────────────────────────────────────────────────────────┘
┌───────────────────────────────────────────────────────────────────────┐
│ CELERY workers + beat:                                                 │
│  analyze_video, collect_videos(beat), ping,                            │
│  generate_digest(beat daily), scan_and_notify(beat 300s) ── Redis broker│
└───────────────────────────────────────────────────────────────────────┘
Наблюдаемость: Prometheus / OpenTelemetry / Sentry (observability.py)

Потоки данных:
 Источник ─collectors→ raw_payloads/collected_videos ─pipeline→ transcripts/ocr_results/
   detections/faces/entities ─risk_engine→ cases(+risk_scores) ─alerting→ alerts/activity_events
 cases/entities ─sync-graph→ Neo4j ─graph_intel→ /graph/*
 alerts ─scan_and_notify→ SMTP/webhook ; activity ─generate_digest→ digests
 cases ─embeddings→ case_embeddings ─similar/copilot→ ответы
```

## 7. Матрица ролей и доступов

[ФАКТ: при AUTH_ENABLED=false get_current_user/require_role возвращают синтетического admin; admin удовлетворяет любую роль. В коде явный require_role навешан ТОЛЬКО на gdpr.py — остальные эндпоинты не проверяют роль на уровне зависимости. Колонки ниже отражают **проектную** модель доступа; фактическое принуждение помечено отдельно.]

| Группа функционала | admin | analyst | viewer | dev (AUTH off) | Принуждение в коде |
|---|---|---|---|---|---|
| Чтение (cases/entities/graph/analytics/dashboard) | R | R | R | R(admin) | [ПРЕДПОЛОЖЕНИЕ — не навешано] |
| Ревью/вердикты/workflow/action | RW | RW | — | RW | [ПРЕДПОЛОЖЕНИЕ — не навешано] |
| Ручной ввод/media/collectors run | RW | RW | — | RW | [ПРЕДПОЛОЖЕНИЕ — не навешано] |
| Watchlists/monitors/alerts | RW | RW | R(alerts) | RW | [ПРЕДПОЛОЖЕНИЕ — не навешано] |
| AI/copilot/similar | RW | RW | — | RW | [ПРЕДПОЛОЖЕНИЕ — не навешано] |
| Rules/risk-weights/risk train | RW | R(rules) | — | RW | [ПРЕДПОЛОЖЕНИЕ — не навешано] |
| Admin (reseed/sync-graph/stats) | RW | — | — | RW | [ПРЕДПОЛОЖЕНИЕ — не навешано] |
| System config / llm-usage / audit | RW | — | — | RW | [ПРЕДПОЛОЖЕНИЕ — не навешано] |
| GDPR delete/export | RW | — | — | RW | [ФАКТ — require_role("admin")] |
| Auth (login/register/me) | n/a | n/a | n/a | n/a | get_current_user только на /auth/me [ФАКТ] |

Риск аудита [ФАКТ]: за исключением `/gdpr/*`, отсутствует серверное принуждение ролей — при AUTH_ENABLED=true любой аутентифицированный пользователь (включая viewer) технически проходит к привилегированным эндпоинтам, т.к. зависимость require_role не подключена. Рекомендация — навесить require_role на admin/analyst-операции.

## 8. Матрица API и сервисов

| Endpoint | Метод | Роутер | Сервисы/провайдеры | Таблицы (R/W) | Интеграции | Очередь/событие |
|---|---|---|---|---|---|---|
| /ingest/run | POST | ingest | ingestion.collect, pipeline.analyze, alerting.evaluate | R: sources; W: videos, cases, transcripts, detections, ocr_results, entities, case_entities, alerts, activity_events, raw_payloads, collected_videos | collectors, providers | ActivityEvent; alert [ФАКТ] |
| /collectors/{platform}/run | POST | collectors | collectors/{platform} -> pipeline | W: raw_payloads, collected_videos, videos, cases | YouTube/Telegram/IG/TikTok | — |
| /manual/post | POST | manual | pipeline.analyze, openai_llm.assess | W: accounts, videos, cases, entities | OpenAI | — [ФАКТ] |
| /manual/batch | POST | batch | pipeline.analyze (цикл) | W: cases, videos | providers | — |
| /media/upload | POST | media | asr/ocr/phash | W: media_hashes, videos, cases | whisper/ocr/imagehash | — |
| /videos/{id}/reanalyze | POST | videos | pipeline.analyze | R/W: videos, cases | providers | — |
| /cases | GET | cases | — | R: cases | — | — |
| /cases/{id} | GET | cases | — | R: cases, entities, detections | — | — |
| /cases/{id}/status | PATCH | cases | — | W: cases, activity_events | — | ActivityEvent |
| /cases/{id}/workflow | GET | workflow | _build_workflow | R: cases, entities, watchlists, videos | — | — [ФАКТ] |
| /cases/{id}/action | POST | workflow | — | W: cases, watchlists, entity_monitors, activity_events | — | ActivityEvent [ФАКТ] |
| /cases/{id}/review, /cases/bulk-review | POST | review | — | W: cases, activity_events | — | ActivityEvent |
| /cases/{id}/similar | GET | similar | intel_embeddings.similar_cases | R: cases, case_embeddings | OpenAI | — [ФАКТ] |
| /similar/rebuild | POST | similar | intel_embeddings.build_embeddings | W: case_embeddings | OpenAI | — [ФАКТ] |
| /cases/{id}/duplicates | GET | duplicates | phash | R: media_hashes, cases | imagehash | — |
| /cases/{id}/complaint | POST | compliance | — | R: cases | — | — |
| /cases/{id}/bundle.zip | GET | export_bundle | сборка артефактов | R: cases, transcripts, detections | — | — |
| /reports/{id}.pdf | GET | reports | PDF-генератор | R: cases | — | — |
| /ai/investigator, /ai/analyst, /ai/classify, /copilot, /copilot/v2 | POST | ai/analyst/classify/copilot | ai_intel, copilot_rag, llm | R: cases, entities, case_embeddings | OpenAI/Anthropic | llm_budget |
| /ner/extract | POST | ner | providers/ner | W: entities | spaCy/Anthropic | — |
| /asr/transcribe | POST | asr | providers/asr | W: transcripts | faster-whisper | — |
| /faces/search | POST | faces | providers/faces | R/W: faces | InsightFace | — |
| /geo/resolve | POST | geo_intel | providers/geo, enrichment | W: enrichment_history | GeoIP2/dns/phone | — |
| /enrichment/{id}/refresh | POST | enrichment | enrichment/* | W: enrichment_history | geo/whois | — |
| /graph, /graph/* | GET | graph/graph_intel | graph_intel, neo4j_client | R: cases, entities, case_relations | Neo4j | — |
| /graph/rebuild, /admin/sync-graph | POST | graph_intel/admin | graph_builder | R: cases, entities; W: Neo4j | Neo4j | — |
| /watchlists (CRUD) | GET/POST/DELETE | watchlists | — | R/W: watchlists | — | — |
| /alerts, /alerts/{id}/read | GET/POST | watchlists | — | R/W: alerts | — | — |
| /monitors | GET/POST/DELETE | intel_ops | — | R/W: entity_monitors | — | — |
| /rules (CRUD), /rules/evaluate | GET/POST/DELETE | rules | alerting, risk_engine | R/W: alert_rules; R: cases | — | alert |
| /system/risk-weights | GET/POST | rules | risk_engine | R/W: app_settings | — | — |
| /audit | GET | rules | — | R: audit_logs | — | — |
| /risk/score/{id}, /risk/train | POST | risk | ml/, risk_engine | R/W: risk_scores | — | — |
| /digests, /digests/run | GET/POST | digests | tasks_digest.generate_digest | R/W: digests | OpenAI/SMTP | generate_digest [ФАКТ] |
| /notify/test, /notify/status | POST/GET | digests | notify.notify_all | R: app_settings | SMTP/webhook | — |
| /admin/reseed | POST | admin | seed.py | W: все таблицы | — | — |
| /system/config | GET/POST | system | settings_store | R/W: app_settings | — | — |
| /gdpr/export, /gdpr/delete | GET/POST | gdpr | pii | R/W: users, cases, accounts | — | — [ФАКТ require_role admin] |
| /auth/* | POST/GET | auth | security/auth | R/W: users, refresh_tokens | JWT | — |
| /stream | GET | stream | SSE | R: activity_events, alerts | — | SSE-события |

## 9. Матрица данных и сущностей (29 таблиц)

[FK подтверждены чтением моделей; ключевые поля помимо FK — [ПРЕДПОЛОЖЕНИЕ] где не зачитаны построчно.]

| Таблица | Назначение | Ключевые поля | Связи (FK) | Кто пишет | Кто читает |
|---|---|---|---|---|---|
| accounts | Отслеживаемые аккаунты | id, username, platform, followers, avg_risk, verified [ФАКТ частично] | — | manual.account, collectors | /accounts, pipeline |
| campaigns | Кампании дезинформации | id, name [ПРЕДП] | — | seed, intel | /campaigns, workflow |
| videos | Видео/посты | id, account_id, campaign_id, source_id, title [ФАКТ FK] | accounts, campaigns, sources | ingestion, manual, media | /videos, pipeline, cases |
| cases | Кейсы (инциденты) | id, video_id, source_id, status, analyst_verdict, risk_score, risk_speech/ocr/visual/metadata/network, verdict, assignee, reviewed_at [ФАКТ] | videos, sources | ingestion, manual, workflow, review | большинство роутеров |
| entities | Сущности (лица/кошельки/домены) | id, type, value, risk [ФАКТ value/type/risk] | — | pipeline.extract_entities, ner | /entities, graph, workflow |
| case_entities | Связь кейс↔сущность | id, case_id, entity_id [ФАКТ FK] | cases, entities | pipeline | graph, case-views |
| case_relations | Связь кейс↔кейс | id, case_id, related_case_id [ФАКТ FK] | cases, cases | intel/graph | graph, networks |
| sources | Источники сбора | id, flagged, enabled [ФАКТ flagged] | — | ingest toggle, ingestion | /sources, collectors |
| activity_events | Лента активности | id, kind, actor, case_id, message, meta [ФАКТ] | cases | ingestion, workflow, review | /activity, /stream, digest |
| watchlists | Списки наблюдения | id, term, type, severity, note [ФАКТ] | — | watchlists CRUD, workflow.watchlist_entities | alerting, /watchlists |
| alerts | Срабатывания | id, case_id, watchlist_id, created_at, read [ФАКТ FK] | cases, watchlists | alerting.evaluate | /alerts, scan_and_notify |
| comments | Комментарии к кейсам | id, case_id, text [ФАКТ FK] | cases | /cases/{id}/comments POST | comments-analysis |
| app_settings | Настройки/состояние | key, value (notify_min_risk, risk-weights, notified-keys) [ФАКТ] | — | system/config, scan_and_notify | notify, rules, digest |
| audit_logs | Журнал аудита | id, action, actor [ПРЕДП] | — | security middleware | /audit |
| users | Пользователи | id, email, role, is_active, password_hash [ФАКТ role/email] | — | auth.register/seed-admin | auth, gdpr |
| refresh_tokens | Refresh-токены | id, user_id [ФАКТ FK] | users | auth.login/refresh | auth.refresh |
| alert_rules | Правила алертов | id, name, condition [ПРЕДП] | — | rules CRUD | rules.evaluate, alerting |
| raw_payloads | Сырые ответы коллекторов | id, payload [ПРЕДП] | — | collectors | /collectors/raw/{id}, collected_videos |
| collected_videos | Собранные видео (сырьё) | id, raw_payload_id [ФАКТ FK] | raw_payloads | collectors | ingestion |
| detections | Визуальные детекции | id, case_id, label, conf [ФАКТ FK case] | cases | pipeline.detect_objects | /cases/{id}, bundle |
| faces | Лица | id, case_id, embedding [ФАКТ FK case] | cases | providers/faces | /faces/search |
| ocr_results | Результаты OCR | id, case_id, text [ФАКТ FK case] | cases | pipeline.run_ocr | case-views |
| transcripts | Транскрипты | id, video_id, text [ФАКТ FK video] | videos | pipeline.transcribe, asr | case-views, copilot |
| risk_scores | История скоринга | id, case_id, score [ФАКТ FK case] | cases | risk.score/train | /risk/history |
| case_embeddings | Эмбеддинги кейсов | id, case_id(unique), vector [ФАКТ FK unique] | cases | similar/rebuild | similar, copilot |
| enrichment_history | История обогащения | id, entity_id, data [ФАКТ FK entity] | entities | enrichment.refresh, geo | /enrichment/{id} |
| entity_monitors | Мониторы сущностей | id, entity_id, baseline_cases, baseline_risk, active [ФАКТ] | entities | workflow.monitor_entities, /monitors | scan_and_notify, /monitors |
| media_hashes | Перцептивные хэши | id, video_id, case_id, phash [ФАКТ FK] | videos, cases | media.upload | /cases/{id}/duplicates |
| digests | Сгенерированные дайджесты | id, body, period, created_at [ФАКТ id/created] | — | generate_digest | /digests |

Ключевые файлы для верификации: `/var/www/ai-media-watch/backend/app/pipeline.py`, `/var/www/ai-media-watch/backend/app/ingestion.py`, `/var/www/ai-media-watch/backend/app/routers/workflow.py`, `/var/www/ai-media-watch/backend/app/tasks_digest.py`, `/var/www/ai-media-watch/backend/app/security/auth.py`, `/var/www/ai-media-watch/backend/app/capabilities.py`, `/var/www/ai-media-watch/backend/app/models*.py`, `/var/www/ai-media-watch/backend/app/routers/gdpr.py`.
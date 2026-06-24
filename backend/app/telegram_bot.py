"""WS-D — Citizen Telegram bot (receiving).

Any Telegram user can send the bot a URL, photo, video, text or a company BIN and receive an
instant AI fraud assessment. The bot speaks Kazakh / Russian / English (per-user preference),
shows a persistent reply-keyboard menu, and renders structured, actionable verdicts. Runs as a
SINGLE getUpdates long-poll in a daemon thread inside the backend process (one consumer → no
409 conflict, no extra service). The operator's outbound high-risk alerts (notify.send_telegram)
are a separate path and are not touched here.

Design constraints honoured:
  * Reuse — analysis calls the SAME pipeline (routers.media._process_media / media_fetch /
    risk_engine) directly IN-PROCESS — no re-implementation, and independent of AUTH_ENABLED.
  * Privacy — Telegram user_id is NEVER stored in plaintext: only a salted sha256[:16] hash.
  * Anti-abuse — Redis: 10 requests/day per user + a 3s flood gate between messages.
  * Secrets from ENV only. Never raises into the poll loop.
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading

from app.capabilities import env
from app.config import settings

logger = logging.getLogger("amw.citizen_bot")

_API = "https://api.telegram.org"
_MAX_FILE_MB = 50
_URL_RE = re.compile(r"(https?://\S+|t\.me/\S+)", re.IGNORECASE)
_YT_ID_RE = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{6,})")


# ---------------------------------------------------------------------------
# Privacy / identity
# ---------------------------------------------------------------------------
def hash_user(user_id) -> str:
    """Salted, irreversible pseudonym for a Telegram user_id (sha256[:16])."""
    salt = env("JWT_SECRET", "amw-citizen-salt")
    return hashlib.sha256(f"{user_id}:{salt}".encode()).hexdigest()[:16]


def _is_operator(chat_id) -> bool:
    return bool(settings.telegram_chat_id) and str(chat_id) == str(settings.telegram_chat_id)


def _unlimited_ids() -> set[str]:
    raw = env("CITIZEN_UNLIMITED_IDS", "") or getattr(settings, "citizen_unlimited_ids", "") or ""
    return {x.strip() for x in raw.split(",") if x.strip()}


def _is_unlimited(user_id) -> bool:
    """Operators / allow-listed testers bypass the daily + flood limits.
    Matched on the RAW Telegram id (the allowlist holds raw ids); only hashes are stored."""
    return str(user_id) in _unlimited_ids() or _is_operator(user_id)


# ---------------------------------------------------------------------------
# Redis anti-abuse (fail-open — a Redis hiccup must never block a citizen)
# ---------------------------------------------------------------------------
def _redis():
    import redis  # lazy

    return redis.from_url(settings.redis_url, socket_connect_timeout=3)


def _rate_ok(user_id) -> bool:
    try:
        r = _redis()
        key = f"citizen:rl:{hash_user(user_id)}"
        n = r.incr(key)
        if n == 1:
            r.expire(key, 86400)
        return int(n) <= int(settings.citizen_daily_limit)
    except Exception as exc:  # noqa: BLE001
        logger.info("rate-limit check skipped (redis): %s", exc)
        return True


def _flood_ok(user_id) -> bool:
    try:
        r = _redis()
        key = f"citizen:flood:{hash_user(user_id)}"
        if r.get(key):
            return False
        r.set(key, "1", ex=3)
        return True
    except Exception:  # noqa: BLE001
        return True


# ---------------------------------------------------------------------------
# Bot API
# ---------------------------------------------------------------------------
def _token() -> str:
    return settings.telegram_bot_token or ""


def _api(method: str, *, http_timeout: float = 15.0, **params) -> dict:
    """Call a Bot API method. ``http_timeout`` is the httpx read timeout; any other kwarg
    (incl. Telegram's own long-poll ``timeout``) is forwarded to the API as a JSON param."""
    import httpx  # lazy

    url = f"{_API}/bot{_token()}/{method}"
    with httpx.Client(timeout=http_timeout) as c:
        resp = c.post(url, json=params)
    try:
        return resp.json()
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": resp.text[:200]}


def _send(chat_id, text: str, reply_markup: dict | None = None) -> int | None:
    """Send a Markdown message; returns the message_id (for later editing) or None."""
    payload = {
        "chat_id": chat_id, "text": text[:4096], "parse_mode": "Markdown",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        r = _api("sendMessage", **payload)
        if not r.get("ok"):
            # Markdown can fail on stray characters → retry as plain text.
            payload.pop("parse_mode", None)
            r = _api("sendMessage", **payload)
        return (r.get("result") or {}).get("message_id")
    except Exception as exc:  # noqa: BLE001
        logger.warning("citizen bot send failed: %s", exc)
        return None


def _edit(chat_id, message_id, text: str, reply_markup: dict | None = None) -> None:
    """Edit a previously-sent message in place (progress → verdict). Inline markup only."""
    if not message_id:
        _send(chat_id, text, reply_markup=reply_markup)
        return
    payload = {
        "chat_id": chat_id, "message_id": message_id, "text": text[:4096],
        "parse_mode": "Markdown", "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        r = _api("editMessageText", **payload)
        if not r.get("ok"):
            payload.pop("parse_mode", None)
            _api("editMessageText", **payload)
    except Exception as exc:  # noqa: BLE001
        logger.warning("citizen bot edit failed: %s", exc)


def _typing(chat_id) -> None:
    """Show the 'typing…' chat action so the bot feels responsive during analysis."""
    try:
        _api("sendChatAction", http_timeout=8, chat_id=chat_id, action="typing")
    except Exception:  # noqa: BLE001
        pass


def _download_file(file_id: str) -> bytes | None:
    import httpx  # lazy

    try:
        gf = _api("getFile", file_id=file_id)
        if not gf.get("ok"):
            return None
        path = gf["result"]["file_path"]
        url = f"{_API}/file/bot{_token()}/{path}"
        with httpx.Client(timeout=90.0) as c:
            resp = c.get(url)
        resp.raise_for_status()
        return resp.content
    except Exception as exc:  # noqa: BLE001
        logger.warning("citizen bot file download failed: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Internal analysis (reuses the real pipeline via the backend's own HTTP API)
# ---------------------------------------------------------------------------
def detect_platform(url: str) -> str:
    u = (url or "").lower()
    if "youtube.com" in u or "youtu.be" in u:
        return "YouTube"
    if "tiktok.com" in u:
        return "TikTok"
    if "instagram.com" in u:
        return "Instagram"
    if "t.me/" in u or "telegram" in u:
        return "Telegram"
    return "URL"


def _ingest_url(url: str) -> dict:
    """Download + analyse a URL through the SHARED pipeline, IN-PROCESS.

    Mirrors routers.media.ingest_url (media_fetch.download → _process_media) but calls it
    directly — no internal HTTP hop, so it is independent of AUTH_ENABLED / bearer tokens.
    """
    from app.database import SessionLocal
    from app.providers import media_fetch
    from app.routers.media import _ingest_source, _process_media

    if not media_fetch.is_fetchable(url):
        return {"status": "error", "error": "Нужна публичная http(s)-ссылка на видео."}
    if not media_fetch.available():
        return {"status": "error", "error": "Загрузчик видео недоступен (yt-dlp/ffmpeg)."}
    data = media_fetch.download(url, max_seconds=180, max_mb=50)
    if not data:
        return {"status": "error",
                "error": "Не удалось скачать видео (приватное / гео-блок / таймаут / >50MB)."}
    db = SessionLocal()
    try:
        res = _process_media(
            db, data=data, filename="video.mp4", content_type="video/mp4",
            platform=detect_platform(url), media_url=url, source=_ingest_source(db),
            actor="citizen-bot",
        )
        res["url"] = url
        return res
    finally:
        db.close()


def _upload_bytes(data: bytes, filename: str, content_type: str, platform: str) -> dict:
    """Analyse uploaded media bytes through the SHARED pipeline, IN-PROCESS (no HTTP/auth)."""
    from app.database import SessionLocal
    from app.routers.media import _process_media

    db = SessionLocal()
    try:
        return _process_media(
            db, data=data, filename=filename, content_type=content_type,
            platform=platform, actor="citizen-bot",
        )
    finally:
        db.close()


def _label_of(o) -> str:
    """Readable label from a detected-object entry (dict {'label':..} or a bare string)."""
    if isinstance(o, dict):
        return str(o.get("label") or o.get("value") or o.get("name") or "").strip()
    return str(o or "").strip()


def _text_of(x) -> str:
    """Readable text from an OCR-evidence entry (dict {'text':..} or a bare string)."""
    if isinstance(x, dict):
        return str(x.get("text") or "").strip()
    return str(x or "").strip()


def _existing_case_result(url: str) -> dict | None:
    """Instant answer from an already-analysed case (e.g. CASE-2026-0252) — no re-download."""
    from app.database import SessionLocal
    from app.models import Case, Video

    m = _YT_ID_RE.search(url or "")
    needle = m.group(1) if m else (url or "").split("?")[0]
    if not needle:
        return None
    db = SessionLocal()
    try:
        case = (
            db.query(Case).join(Video, Video.id == Case.video_id)
            .filter(Video.url.contains(needle))
            .order_by(Case.risk_score.desc()).first()
        )
        if not case:
            return None
        video = db.get(Video, case.video_id) if case.video_id else None
        # Case.detected_objects / ocr_evidence are persisted as dicts
        # ({'label':..,'confidence':..} / {'text':..,'frame':..}) — not plain strings.
        # Normalise to readable labels so the citizen reply isn't a dict dump.
        labels = [_label_of(o) for o in (case.detected_objects or [])]
        labels = [l for l in labels if l]
        brands = [l.split(":", 1)[1].strip() for l in labels if l.startswith("Бренд:")]
        plain = [l for l in labels if not l.startswith("Бренд:")]
        ocr_join = " ".join(t for t in (_text_of(x) for x in (case.ocr_evidence or [])) if t)
        return {
            "status": "ok", "case_id": case.id, "risk_score": case.risk_score or 0,
            "category": case.category or "", "severity": case.severity or "",
            "summary": case.summary or "", "verdict": case.verdict or "",
            "transcript": (video.transcript if video else "") or "",
            "brands": brands, "objects": plain[:8],
            "ocr_text": ocr_join[:400],
            "from_cache": True,
        }
    finally:
        db.close()


def _log_request(user_id, request_type: str, result: dict | None) -> None:
    from app.database import SessionLocal
    from app.models import CitizenRequest

    db = SessionLocal()
    try:
        db.add(CitizenRequest(
            user_hash=hash_user(user_id), request_type=request_type,
            case_id=(result or {}).get("case_id"),
            risk_score=(result or {}).get("risk_score"),
            category=(result or {}).get("category"),
        ))
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.info("citizen request log skipped: %s", exc)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# i18n — three languages (kz / ru / en) + per-user language & conversation state
# ---------------------------------------------------------------------------
LANGS = ("kz", "ru", "en")
_DEFAULT_LANG = "kz"
_LINE = "─────────────────────"


def _lang(user_id) -> str:
    try:
        v = _redis().get(f"citizen:lang:{hash_user(user_id)}")
        v = v.decode() if isinstance(v, bytes) else v
        if v in LANGS:
            return v
    except Exception:  # noqa: BLE001
        pass
    return _DEFAULT_LANG


def _set_lang(user_id, lang: str) -> None:
    if lang not in LANGS:
        return
    try:
        _redis().set(f"citizen:lang:{hash_user(user_id)}", lang)
    except Exception:  # noqa: BLE001
        pass


def _get_state(user_id) -> str:
    try:
        v = _redis().get(f"citizen:state:{hash_user(user_id)}")
        return (v.decode() if isinstance(v, bytes) else v) or ""
    except Exception:  # noqa: BLE001
        return ""


def _set_state(user_id, state: str) -> None:
    try:
        if state:
            _redis().set(f"citizen:state:{hash_user(user_id)}", state, ex=300)
        else:
            _redis().delete(f"citizen:state:{hash_user(user_id)}")
    except Exception:  # noqa: BLE001
        pass


TEXTS: dict[str, dict[str, str]] = {
    "start": {
        "kz": ("*AI MEDIA WATCHER*\nҚаржылық алаяқтықты анықтау жүйесі\n\n"
               "Жүйе әлеуметтік желілердегі заңсыз ойын бизнесі, қаржылық пирамидалар мен "
               "алаяқтықты жасанды интеллект арқылы талдайды.\n\n"
               "Төмендегі мәзірді пайдаланыңыз немесе тікелей сілтеме, сурет, бейне не "
               "мәтін жіберіңіз."),
        "ru": ("*AI MEDIA WATCHER*\nСистема выявления финансового мошенничества\n\n"
               "Сервис анализирует контент соцсетей на признаки незаконного игорного "
               "бизнеса, финансовых пирамид и мошенничества с помощью ИИ.\n\n"
               "Используйте меню ниже или отправьте напрямую ссылку, изображение, видео "
               "или текст."),
        "en": ("*AI MEDIA WATCHER*\nFinancial fraud detection service\n\n"
               "The service uses AI to analyse social-media content for illegal gambling, "
               "financial pyramids and fraud.\n\n"
               "Use the menu below, or send a link, image, video or text directly."),
    },
    "help": {
        "kz": ("*AI MEDIA WATCHER — анықтама*\n" + _LINE + "\n"
               "Тексеруге болады:\n— Сілтеме (YouTube, TikTok, Instagram, Telegram)\n"
               "— Сурет / бейне / аудио (≤50 МБ)\n— Мәтін\n— Компания БСН-і (12 сан)\n\n"
               "Командалар: /start /help /status /history /feedback"),
        "ru": ("*AI MEDIA WATCHER — справка*\n" + _LINE + "\n"
               "Можно проверить:\n— Ссылку (YouTube, TikTok, Instagram, Telegram)\n"
               "— Фото / видео / аудио (≤50 МБ)\n— Текст\n— БИН компании (12 цифр)\n\n"
               "Команды: /start /help /status /history /feedback"),
        "en": ("*AI MEDIA WATCHER — help*\n" + _LINE + "\n"
               "You can check:\n— A link (YouTube, TikTok, Instagram, Telegram)\n"
               "— Photo / video / audio (≤50 MB)\n— Text\n— A company BIN (12 digits)\n\n"
               "Commands: /start /help /status /history /feedback"),
    },
    "btn_url":    {"kz": "Сілтемені тексеру", "ru": "Проверить ссылку", "en": "Check a link"},
    "btn_bin":    {"kz": "БСН тексеру", "ru": "Проверить БИН", "en": "Check a BIN"},
    "btn_media":  {"kz": "Файл / Медиа жіберу", "ru": "Отправить медиа", "en": "Send media"},
    "btn_recent": {"kz": "Соңғы тексерулер", "ru": "Мои проверки", "en": "My checks"},
    "btn_lang":   {"kz": "Тіл / Язык / Language", "ru": "Тіл / Язык / Language",
                   "en": "Тіл / Язык / Language"},
    "btn_help":   {"kz": "Көмек", "ru": "Помощь", "en": "Help"},
    "ask_url":    {"kz": "Тексеру үшін сілтемені жіберіңіз:",
                   "ru": "Отправьте ссылку для проверки:", "en": "Send the link to check:"},
    "ask_bin":    {"kz": "Компанияның БСН-ін жіберіңіз (12 сан):",
                   "ru": "Отправьте БИН компании (12 цифр):",
                   "en": "Send the company BIN (12 digits):"},
    "ask_media":  {"kz": "Сурет, бейне немесе аудио жіберіңіз:",
                   "ru": "Отправьте изображение, видео или аудио:",
                   "en": "Send an image, video or audio:"},
    "progress":   {"kz": "Талдау жүргізілуде…", "ru": "Идёт анализ…", "en": "Analysing…"},
    "ratelimit":  {"kz": "Бүгінгі сұраулар лимиті таусылды ({lim}/{lim}). Ертең қайталаңыз.",
                   "ru": "Лимит запросов на сегодня исчерпан ({lim}/{lim}). Повторите завтра.",
                   "en": "Daily request limit reached ({lim}/{lim}). Try again tomorrow."},
    "unknown":    {"kz": "Тексеру үшін сілтеме, медиа, мәтін немесе БСН жіберіңіз. /help",
                   "ru": "Отправьте ссылку, медиа, текст или БИН для проверки. /help",
                   "en": "Send a link, media, text or BIN to check. /help"},
    "error":      {"kz": "Талдау сәтсіз аяқталды. Кейінірек қайталаңыз.",
                   "ru": "Анализ не выполнен. Попробуйте позже.",
                   "en": "Analysis failed. Please try again later."},
    "dl_fail":    {"kz": "Жүктеу мүмкін болмады (жабық / гео-блок / >50МБ).",
                   "ru": "Не удалось загрузить (приватное / гео-блок / >50МБ).",
                   "en": "Download failed (private / geo-blocked / >50MB)."},
    "too_big":    {"kz": "Файл тым үлкен (лимит 50 МБ).",
                   "ru": "Файл слишком большой (лимит 50 МБ).",
                   "en": "File too large (50 MB limit)."},
    "lang_pick":  {"kz": "Тілді таңдаңыз:", "ru": "Выберите язык:", "en": "Choose a language:"},
    "lang_set":   {"kz": "Тіл қазақ тіліне ауыстырылды.", "ru": "Язык переключён на русский.",
                   "en": "Language switched to English."},
    "recent_title": {"kz": "*Соңғы тексерулер:*", "ru": "*Последние проверки:*",
                     "en": "*Recent checks:*"},
    "recent_empty": {"kz": "Сізде әзірге тексерулер жоқ.", "ru": "У вас пока нет проверок.",
                     "en": "You have no checks yet."},
    "status_usage": {"kz": "Іс нөмірін көрсетіңіз: `/status CASE-2026-0001`",
                     "ru": "Укажите номер дела: `/status CASE-2026-0001`",
                     "en": "Provide a case ID: `/status CASE-2026-0001`"},
    "status_notfound": {"kz": "Мұндай іс табылмады.", "ru": "Дело не найдено.",
                        "en": "Case not found."},
    "status_title": {"kz": "*Істің мәртебесі*", "ru": "*Статус дела*", "en": "*Case status*"},
    "fb_thanks":  {"kz": "Рахмет, бағаңыз жүйені жетілдіреді.",
                   "ru": "Спасибо, ваша оценка улучшает систему.",
                   "en": "Thank you, your feedback improves the system."},
    "fb_ask":     {"kz": "Бұл нәтиже дұрыс па?", "ru": "Результат верный?",
                   "en": "Was this result correct?"},
    "fb_yes":     {"kz": "Дұрыс", "ru": "Верно", "en": "Correct"},
    "fb_no":      {"kz": "Қате", "ru": "Неверно", "en": "Wrong"},
    "result_title": {"kz": "РЕЗУЛЬТАТ ТЕКСЕРУ", "ru": "РЕЗУЛЬТАТ ПРОВЕРКИ",
                     "en": "CHECK RESULT"},
    "lvl_label":  {"kz": "Қауіп деңгейі", "ru": "Уровень риска", "en": "Risk level"},
    "cat_label":  {"kz": "Санаты", "ru": "Категория", "en": "Category"},
    "found_hdr":  {"kz": "НЕ АНЫҚТАЛДЫ:", "ru": "ЧТО ОБНАРУЖЕНО:", "en": "WHAT WAS FOUND:"},
    "why_hdr":    {"kz": "БҰЛ НЕЛІКТЕН ҚАУІПТІ:", "ru": "ПОЧЕМУ ЭТО ОПАСНО:",
                   "en": "WHY THIS IS DANGEROUS:"},
    "do_hdr":     {"kz": "НЕ ІСТЕУ КЕРЕК:", "ru": "ЧТО ДЕЛАТЬ:", "en": "WHAT TO DO:"},
    "case_label": {"kz": "Іс нөмірі", "ru": "Номер дела", "en": "Case ID"},
    "from_cache": {"kz": "Дереккөз: дерекқордан", "ru": "Источник: из базы данных",
                   "en": "Source: from database"},
    "f_brands":   {"kz": "Брендтер", "ru": "Бренды", "en": "Brands"},
    "f_text":     {"kz": "Экран мәтіні", "ru": "Текст на экране", "en": "On-screen text"},
    "f_speech":   {"kz": "Сөйлеу", "ru": "Речь", "en": "Speech"},
    "f_visual":   {"kz": "Визуал", "ru": "Визуал", "en": "Visual"},
    "low_note":   {"kz": ("Алаяқтық белгілері анықталмады. Дегенмен бұл қауіпсіздік кепілі "
                          "емес — кез келген салымнан бұрын ҚР Ұлттық Банкі сайтынан "
                          "лицензияны тексеріңіз."),
                   "ru": ("Признаков мошенничества не выявлено. Однако это не гарантия "
                          "безопасности — проверяйте лицензию на сайте Нацбанка РК перед "
                          "любыми вложениями."),
                   "en": ("No fraud indicators found. This is not a safety guarantee — verify "
                          "the licence on the National Bank of Kazakhstan website before any "
                          "investment.")},
    "afm":        {"kz": ("Хабарласу:\nҚаржылық мониторинг агенттігі (АФМ)\n"
                          "+7 (7172) 70-09-51 | info@afm.gov.kz | https://afm.gov.kz"),
                   "ru": ("Контакты:\nАгентство финансового мониторинга (АФМ)\n"
                          "+7 (7172) 70-09-51 | info@afm.gov.kz | https://afm.gov.kz"),
                   "en": ("Contacts:\nFinancial Monitoring Agency (AFM)\n"
                          "+7 (7172) 70-09-51 | info@afm.gov.kz | https://afm.gov.kz")},
    # BIN check
    "bin_invalid": {"kz": "БСН 12 саннан тұруы керек. Қайта жіберіңіз.",
                    "ru": "БИН должен состоять из 12 цифр. Отправьте снова.",
                    "en": "A BIN must be 12 digits. Please send again."},
    "bin_none":   {"kz": ("Бұл БСН бойынша тіркелген деректер жоқ. Бұл компанияның "
                          "қауіпсіздігіне кепілдік бермейді — сақ болыңыз.\n"
                          "Ресми тексеру: kgd.gov.kz, egov.kz"),
                   "ru": ("По этому БИН зарегистрированных данных нет. Это не гарантирует "
                          "безопасность компании — будьте осторожны.\n"
                          "Официальная проверка: kgd.gov.kz, egov.kz"),
                   "en": ("No records found for this BIN. This does not guarantee the company "
                          "is safe — stay cautious.\nOfficial lookup: kgd.gov.kz, egov.kz")},
    "bin_found":  {"kz": "*БСН ТЕКСЕРУ НӘТИЖЕСІ*", "ru": "*РЕЗУЛЬТАТ ПРОВЕРКИ БИН*",
                   "en": "*BIN CHECK RESULT*"},
    "co_name":    {"kz": "Атауы", "ru": "Название", "en": "Name"},
    "co_bin":     {"kz": "БСН", "ru": "БИН", "en": "BIN"},
    "co_reg":     {"kz": "Тіркелген", "ru": "Зарегистрирована", "en": "Registered"},
    "co_oked":    {"kz": "Қызмет түрі (ОКЭД)", "ru": "Вид деятельности (ОКЭД)",
                   "en": "Activity (OKED)"},
    "co_status":  {"kz": "Мәртебесі", "ru": "Статус", "en": "Status"},
    "co_head":    {"kz": "Басшысы", "ru": "Руководитель", "en": "Director"},
    "co_risk_hdr": {"kz": "ЕСКЕРТУ:", "ru": "ВНИМАНИЕ:", "en": "CAUTION:"},
    "co_flag_own": {"kz": "Біздің базада тәуекел ретінде белгіленген",
                    "ru": "Отмечено в нашей базе как риск",
                    "en": "Flagged as a risk in our database"},
    "co_flag_gambling": {"kz": "Қызмет түрі азартты ойындармен байланысты (ОКЭД 92)",
                         "ru": "Вид деятельности связан с азартными играми (ОКЭД 92)",
                         "en": "Activity relates to gambling (OKED 92)"},
    "co_flag_recent": {"kz": "Компания жақында тіркелген (алаяқтарда жиі кездеседі)",
                       "ru": "Компания зарегистрирована недавно (частый признак схем)",
                       "en": "Company registered recently (common in scams)"},
    "co_flag_inactive": {"kz": "Компания белсенді емес болуы мүмкін",
                         "ru": "Компания может быть неактивна", "en": "Company may be inactive"},
    "co_caveat":  {"kz": ("Компания тізілімде табылды. Бұл адалдыққа кепілдік емес — "
                          "ұсынылған қызметті тіркелген қызмет түрімен салыстырыңыз.\n"
                          "Ресми тексеру: egov.kz, kgd.gov.kz"),
                   "ru": ("Компания найдена в реестре. Это не гарантия добросовестности — "
                          "сверьте вид деятельности с тем, что вам предлагают.\n"
                          "Официальная проверка: egov.kz, kgd.gov.kz"),
                   "en": ("Company found in the registry. This is not proof of good faith — "
                          "compare the registered activity with what is offered to you.\n"
                          "Official check: egov.kz, kgd.gov.kz")},
    "stats_title": {"kz": "*Статистика (бүгін):*", "ru": "*Статистика (сегодня):*",
                    "en": "*Stats (today):*"},
    "status_field": {"kz": "Күйі", "ru": "Состояние", "en": "State"},
}


def t(key: str, lang: str) -> str:
    d = TEXTS.get(key, {})
    return d.get(lang) or d.get(_DEFAULT_LANG) or ""


CATEGORY_NAMES: dict[str, dict[str, str]] = {
    "Illegal Gambling": {"kz": "Заңсыз ойын бизнесі", "ru": "Незаконный игорный бизнес",
                         "en": "Illegal gambling"},
    "Pyramid Scheme": {"kz": "Қаржылық пирамида", "ru": "Финансовая пирамида",
                       "en": "Financial pyramid"},
    "Investment Fraud": {"kz": "Инвестициялық алаяқтық", "ru": "Инвестиционное мошенничество",
                         "en": "Investment fraud"},
    "Crypto Scam": {"kz": "Крипто-алаяқтық", "ru": "Криптомошенничество", "en": "Crypto scam"},
    "Giveaway Scam": {"kz": "Алаяқтық ұтыс", "ru": "Мошеннический розыгрыш",
                      "en": "Giveaway scam"},
    "Без признаков мошенничества": {"kz": "Алаяқтық белгілері жоқ",
                                    "ru": "Признаков мошенничества нет", "en": "No fraud found"},
}

STATUS_NAMES: dict[str, dict[str, str]] = {
    "open": {"kz": "Ашық", "ru": "Открыто", "en": "Open"},
    "in_review": {"kz": "Тексеруде", "ru": "На проверке", "en": "In review"},
    "escalated": {"kz": "Эскалацияланған", "ru": "Эскалировано", "en": "Escalated"},
    "closed": {"kz": "Жабық", "ru": "Закрыто", "en": "Closed"},
}

WHY_DANGER: dict[str, dict[str, str]] = {
    "Illegal Gambling": {
        "kz": "ҚР-да лицензиясыз онлайн-казино заңсыз. Ақшаны шығару мүмкін емес, ұтыстар жалған. Қылмыстық жауапкершілік бар (ҚР ҚК 307-бап).",
        "ru": "Нелицензированные онлайн-казино в РК незаконны. Вывести деньги невозможно, выигрыши фальсифицированы. Уголовно наказуемо (ст. 307 УК РК).",
        "en": "Unlicensed online casinos are illegal in Kazakhstan. Withdrawals are impossible, wins are faked. It is a criminal offence (art. 307 of the Criminal Code).",
    },
    "Pyramid Scheme": {
        "kz": "Алғашқы төлемдер — жай ғана жем. Жаңа қатысушылар таусылғанда схема құлайды, ақшаңыздан айырыласыз.",
        "ru": "Первые выплаты — это приманка. Когда приток новых участников иссякает, схема рушится, и вы теряете все деньги.",
        "en": "Early payouts are just bait. When new recruits dry up the scheme collapses and you lose everything.",
    },
    "Investment Fraud": {
        "kz": "Кепілдендірілген табыс — әрқашан алаяқтық. Бірде-бір лицензияланған брокер тұрақты пайда уәде етпейді.",
        "ru": "Гарантированная доходность — всегда обман. Ни один лицензированный брокер не обещает фиксированную прибыль.",
        "en": "Guaranteed returns are always a scam. No licensed broker promises a fixed profit.",
    },
    "Crypto Scam": {
        "kz": "«Тегін» токендер мен әмиян қосу — қаражатыңызды ұрлау тәсілі. Аударым қайтарылмайды.",
        "ru": "«Бесплатные» токены и подключение кошелька — способ украсть ваши средства. Перевод необратим.",
        "en": "‘Free’ tokens and wallet-connect requests are ways to steal your funds. Transfers are irreversible.",
    },
    "Giveaway Scam": {
        "kz": "Жүлдені «алу үшін» ешқашан төлемеңіз. Нағыз ұтыс алдын ала төлем талап етпейді.",
        "ru": "Никогда не платите «комиссию за получение приза». Настоящий розыгрыш не требует предоплаты.",
        "en": "Never pay a ‘fee to receive a prize’. A genuine giveaway never asks for an upfront payment.",
    },
}

WHAT_TO_DO: dict[str, dict[str, str]] = {
    "_default": {
        "kz": "1. Ақша аудармаңыз, тіркелмеңіз\n2. Карта деректерін бермеңіз\n3. АФМ-ге хабарлаңыз: +7 (7172) 70-09-51",
        "ru": "1. Не переводите деньги и не регистрируйтесь\n2. Не передавайте данные карты\n3. Сообщите в АФМ: +7 (7172) 70-09-51",
        "en": "1. Do not transfer money or register\n2. Do not share card details\n3. Report to AFM: +7 (7172) 70-09-51",
    },
}


def category_display(cat_en: str, lang: str) -> str:
    return CATEGORY_NAMES.get(cat_en, {}).get(lang) or cat_en or "—"


def _risk_level(risk: float) -> str:
    if risk >= 85:
        return "critical"
    if risk >= 70:
        return "high"
    if risk >= 50:
        return "medium"
    return "low"


_LEVEL_NAMES = {
    "critical": {"kz": "ӨТЕ ЖОҒАРЫ", "ru": "КРИТИЧЕСКИЙ", "en": "CRITICAL"},
    "high": {"kz": "ЖОҒАРЫ", "ru": "ВЫСОКИЙ", "en": "HIGH"},
    "medium": {"kz": "ОРТАША", "ru": "СРЕДНИЙ", "en": "MEDIUM"},
    "low": {"kz": "ТӨМЕН", "ru": "НИЗКИЙ", "en": "LOW"},
}


def build_findings_block(result: dict, lang: str = _DEFAULT_LANG) -> str:
    parts = []
    brands = result.get("brands") or []
    if brands:
        parts.append(f"— {t('f_brands', lang)}: {', '.join(str(b) for b in brands[:5])}")
    ocr = (result.get("ocr_text") or "").strip()
    if ocr:
        parts.append(f"— {t('f_text', lang)}: «{ocr[:120]}»")
    tr = (result.get("transcript") or "").strip()
    if tr:
        parts.append(f"— {t('f_speech', lang)}: «{tr[:120]}»")
    objects = result.get("objects") or []
    if objects:
        parts.append(f"— {t('f_visual', lang)}: {', '.join(str(o) for o in objects[:5])}")
    return "\n".join(parts)


def format_citizen_response(result: dict, lang: str = _DEFAULT_LANG) -> str:
    if (result or {}).get("status") == "error":
        return t("error", lang)

    risk = float(result.get("risk_score") or 0)
    level = _risk_level(risk)
    cat_en = result.get("category") or ""
    marker = "⚠️ " if risk >= 70 else ""

    lines = [
        f"{marker}*{t('result_title', lang)}*", _LINE,
        f"{t('lvl_label', lang)}: *{_LEVEL_NAMES[level][lang]}* — {risk:.0f}%",
        f"{t('cat_label', lang)}: {category_display(cat_en, lang)}",
    ]
    if result.get("from_cache"):
        lines.append(t("from_cache", lang))

    findings = build_findings_block(result, lang)
    if findings:
        lines += ["", t("found_hdr", lang), findings]

    if risk >= 50 and cat_en in WHY_DANGER:
        lines += ["", t("why_hdr", lang), WHY_DANGER[cat_en][lang]]
        lines += ["", t("do_hdr", lang),
                  WHAT_TO_DO.get(cat_en, WHAT_TO_DO["_default"])[lang]]
    elif risk < 50:
        lines += ["", t("low_note", lang)]

    if risk >= 70:
        lines += ["", t("afm", lang)]

    if result.get("case_id"):
        lines += ["", f"{t('case_label', lang)}: {result['case_id']}"]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Keyboards
# ---------------------------------------------------------------------------
_BTN_ACTION = {
    "btn_url": "url", "btn_bin": "bin", "btn_media": "media",
    "btn_recent": "recent", "btn_lang": "lang", "btn_help": "help",
}


def _menu_keyboard(lang: str) -> dict:
    """Persistent bottom reply-keyboard (always visible), localized."""
    return {
        "keyboard": [
            [{"text": t("btn_url", lang)}, {"text": t("btn_bin", lang)}],
            [{"text": t("btn_media", lang)}, {"text": t("btn_recent", lang)}],
            [{"text": t("btn_lang", lang)}, {"text": t("btn_help", lang)}],
        ],
        "resize_keyboard": True,
        "is_persistent": True,
    }


def _lang_keyboard() -> dict:
    return {"inline_keyboard": [[
        {"text": "Қазақша 🇰🇿", "callback_data": "lang:kz"},
        {"text": "Русский 🇷🇺", "callback_data": "lang:ru"},
        {"text": "English 🇬🇧", "callback_data": "lang:en"},
    ]]}


def _feedback_keyboard(case_id: str, lang: str) -> dict:
    cid = case_id or "-"
    return {"inline_keyboard": [[
        {"text": f"✓ {t('fb_yes', lang)}", "callback_data": f"fb:correct:{cid}"},
        {"text": f"✗ {t('fb_no', lang)}", "callback_data": f"fb:wrong:{cid}"},
    ]]}


def _button_action(text: str) -> str | None:
    """Map a tapped reply-keyboard label (any language) back to its action."""
    for key, action in _BTN_ACTION.items():
        for lng in LANGS:
            if TEXTS[key][lng] == text:
                return action
    return None


def _analyze_text(text: str) -> dict:
    """Score raw text in-process (no download): risk_engine lexical floor + LLM assess.
    Returns a citizen-result dict (no Case is created for a plain-text check)."""
    from app.providers import openai_llm
    from app.risk_engine import detect_category, lexical_floor

    floor_risk, floor_cat, terms = lexical_floor(text)
    risk = floor_risk
    cat = floor_cat or (detect_category(text)[0] if terms else "")
    summary = ""
    try:
        a = openai_llm.assess(text)
        if a.get("mode") in ("real", "ollama"):
            if float(a.get("risk") or 0) > risk:
                risk = float(a["risk"])
                cat = a.get("category") or cat
            summary = a.get("summary", "")
    except Exception as exc:  # noqa: BLE001
        logger.info("text assess skipped: %s", exc)
    return {
        "status": "ok", "case_id": None, "risk_score": round(risk, 1),
        "category": cat or "Без признаков мошенничества", "summary": summary,
        "ocr_text": "", "brands": [], "objects": [], "transcript": text[:200],
    }


def _store_feedback(user_id, case_id: str, verdict: str) -> None:
    from app.database import SessionLocal
    from app.models import CitizenRequest

    db = SessionLocal()
    try:
        db.add(CitizenRequest(user_hash=hash_user(user_id), request_type="feedback",
                              case_id=case_id or None, feedback=verdict))
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Update handling
# ---------------------------------------------------------------------------
def _analyze_and_reply(chat_id, user_id, kind: str, runner, lang: str) -> None:
    """Shared flow: typing → progress message (with menu) → run → edit into the verdict
    (+ inline feedback buttons). One message edited through stages, never a wall of replies."""
    _typing(chat_id)
    pid = _send(chat_id, t("progress", lang), reply_markup=_menu_keyboard(lang))
    try:
        result = runner() or {"status": "error"}
    except Exception:  # noqa: BLE001
        logger.exception("citizen analysis failed")
        result = {"status": "error"}
    fb = (_feedback_keyboard(result.get("case_id"), lang)
          if result.get("status") == "ok" and result.get("case_id") else None)
    _edit(chat_id, pid, format_citizen_response(result, lang), reply_markup=fb)
    _log_request(user_id, kind, result if result.get("status") == "ok" else None)


def _handle_url(chat_id, user_id, url: str, lang: str) -> None:
    def run():
        r = _existing_case_result(url)
        return r if r is not None else _ingest_url(url)
    _analyze_and_reply(chat_id, user_id, "url", run, lang)


def _handle_text(chat_id, user_id, text: str, lang: str) -> None:
    _analyze_and_reply(chat_id, user_id, "text", lambda: _analyze_text(text), lang)


def _handle_photo(chat_id, user_id, photos: list, lang: str) -> None:
    file_id = photos[-1]["file_id"]  # highest resolution

    def run():
        data = _download_file(file_id)
        if not data:
            return {"status": "error", "error": t("dl_fail", lang)}
        return _upload_bytes(data, "photo.jpg", "image/jpeg", "Instagram")
    _analyze_and_reply(chat_id, user_id, "photo", run, lang)


def _handle_video(chat_id, user_id, media: dict, kind: str, lang: str) -> None:
    size = media.get("file_size") or 0
    if size and size > _MAX_FILE_MB * 1024 * 1024:
        _send(chat_id, t("too_big", lang), reply_markup=_menu_keyboard(lang))
        return
    fid = media["file_id"]
    fname = media.get("file_name") or ("video.mp4" if kind == "video" else "file.bin")
    ctype = media.get("mime_type") or ("video/mp4" if kind == "video" else "application/octet-stream")

    def run():
        data = _download_file(fid)
        if not data:
            return {"status": "error", "error": t("dl_fail", lang)}
        return _upload_bytes(data, fname, ctype, "Telegram")
    _analyze_and_reply(chat_id, user_id, "video", run, lang)


def _own_flag(digits: str) -> str | None:
    """Strongest signal: is this BIN already referenced by a flagged Account/Entity in our DB?"""
    from app.database import SessionLocal
    from app.models import Account, Entity

    db = SessionLocal()
    try:
        acc = (db.query(Account)
               .filter(Account.notes.contains(digits) | Account.license_no.contains(digits))
               .first())
        if acc:
            return f"{acc.display_name or acc.username} ({acc.status}, риск {acc.avg_risk or 0:.0f}%)"
        ent = db.query(Entity).filter(Entity.value.contains(digits)).first()
        if ent:
            return f"{ent.type}: {ent.value}"
    except Exception as exc:  # noqa: BLE001
        logger.info("own-flag lookup skipped: %s", exc)
    finally:
        db.close()
    return None


def _handle_bin(chat_id, user_id, raw: str, lang: str) -> None:
    """Company BIN (БСН) check: our own flagged entities + the official egov registry.
    Never fabricates — an unknown BIN returns the honest 'no data ≠ safe' notice + links."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) != 12:
        _send(chat_id, t("bin_invalid", lang), reply_markup=_menu_keyboard(lang))
        return
    _typing(chat_id)
    own = _own_flag(digits)
    try:
        from app.providers import company_registry as cr

        rec = cr.lookup_bin(digits)
        sig = cr.risk_signals(rec) if rec else {"notes": []}
    except Exception as exc:  # noqa: BLE001
        logger.info("registry lookup skipped: %s", exc)
        rec, sig = None, {"notes": []}

    if rec:
        oked = rec.get("oked_code") or "—"
        oked_full = oked + (f" — {rec['oked_name']}" if rec.get("oked_name") else "")
        lines = [
            t("bin_found", lang), _LINE,
            f"{t('co_name', lang)}: {rec.get('name') or rec.get('name_kk') or '—'}",
            f"{t('co_bin', lang)}: {digits}",
            f"{t('co_reg', lang)}: {rec.get('registration_date') or '—'}",
            f"{t('co_oked', lang)}: {oked_full}",
            f"{t('co_status', lang)}: {rec.get('status') or '—'}",
        ]
        if rec.get("head_name"):
            lines.append(f"{t('co_head', lang)}: {rec['head_name']}")
        flags = []
        if own:
            flags.append(f"{t('co_flag_own', lang)} — {own}")
        if "oked_gambling" in sig["notes"]:
            flags.append(t("co_flag_gambling", lang))
        if "recent" in sig["notes"]:
            flags.append(t("co_flag_recent", lang))
        if "inactive" in sig["notes"]:
            flags.append(t("co_flag_inactive", lang))
        if flags:
            lines += ["", t("co_risk_hdr", lang)] + [f"— {f}" for f in flags]
        lines += ["", t("co_caveat", lang)]
        _send(chat_id, "\n".join(lines), reply_markup=_menu_keyboard(lang))
    elif own:
        # Not in the public registry, but we flagged it ourselves — surface that + honest note.
        _send(chat_id, f"{t('bin_found', lang)}\n{_LINE}\n— {t('co_flag_own', lang)} — {own}"
                       f"\n\n{t('bin_none', lang)}", reply_markup=_menu_keyboard(lang))
    else:
        _send(chat_id, t("bin_none", lang), reply_markup=_menu_keyboard(lang))
    _log_request(user_id, "bin", {"case_id": None})


def _handle_recent(chat_id, user_id, lang: str) -> None:
    from app.database import SessionLocal
    from app.models import CitizenRequest

    db = SessionLocal()
    try:
        rows = (db.query(CitizenRequest)
                .filter(CitizenRequest.user_hash == hash_user(user_id),
                        CitizenRequest.request_type.in_(["url", "photo", "video", "text", "bin"]))
                .order_by(CitizenRequest.created_at.desc()).limit(3).all())
        items = [(r.risk_score or 0, r.category, r.case_id,
                  r.created_at.strftime("%d.%m %H:%M") if r.created_at else "") for r in rows]
    finally:
        db.close()
    if not items:
        _send(chat_id, t("recent_empty", lang), reply_markup=_menu_keyboard(lang))
        return
    lines = [t("recent_title", lang), _LINE]
    for risk, cat, cid, when in items:
        lines.append(f"— {when} · {risk:.0f}% · {category_display(cat or '', lang)} · {cid or '—'}")
    _send(chat_id, "\n".join(lines), reply_markup=_menu_keyboard(lang))


def _handle_status(chat_id, user_id, case_id: str, lang: str) -> None:
    """/status CASE-2026-XXXX — report the current status/risk/category of a case."""
    case_id = (case_id or "").strip().upper()
    if not case_id:
        _send(chat_id, t("status_usage", lang), reply_markup=_menu_keyboard(lang))
        return
    from app.database import SessionLocal
    from app.models import Case

    db = SessionLocal()
    try:
        case = db.get(Case, case_id)
        if case is None:
            _send(chat_id, t("status_notfound", lang), reply_markup=_menu_keyboard(lang))
            return
        risk = float(case.risk_score or 0)
        level = _risk_level(risk)
        lines = [
            t("status_title", lang), _LINE,
            f"{t('case_label', lang)}: {case.id}",
            f"{t('lvl_label', lang)}: *{_LEVEL_NAMES[level][lang]}* — {risk:.0f}%",
            f"{t('cat_label', lang)}: {category_display(case.category or '', lang)}",
            f"{t('status_field', lang)}: {STATUS_NAMES.get(case.status, {}).get(lang, case.status or '—')}",
        ]
    finally:
        db.close()
    _send(chat_id, "\n".join(lines), reply_markup=_menu_keyboard(lang))


def _handle_stats(chat_id, user_id, lang: str) -> None:
    if not _is_operator(chat_id):
        _send(chat_id, t("unknown", lang), reply_markup=_menu_keyboard(lang))
        return
    from datetime import datetime

    from sqlalchemy import func

    from app.database import SessionLocal
    from app.models import CitizenRequest

    db = SessionLocal()
    try:
        midnight = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        q = db.query(CitizenRequest).filter(CitizenRequest.created_at >= midnight)
        total = q.count()
        high = q.filter(CitizenRequest.risk_score >= 70).count()
        cats = (db.query(CitizenRequest.category, func.count())
                .filter(CitizenRequest.created_at >= midnight,
                        CitizenRequest.category.isnot(None))
                .group_by(CitizenRequest.category)
                .order_by(func.count().desc()).limit(3).all())
    finally:
        db.close()
    lines = [t("stats_title", lang), _LINE,
             f"Барлығы / Всего / Total: {total}",
             f"Жоғары қауіп / Высокий / High: {high}"]
    for c, n in cats:
        lines.append(f"— {category_display(c or '', lang)}: {n}")
    _send(chat_id, "\n".join(lines), reply_markup=_menu_keyboard(lang))


def _handle_button(chat_id, user_id, action: str, lang: str) -> None:
    if action == "url":
        _set_state(user_id, "await_url")
        _send(chat_id, t("ask_url", lang))
    elif action == "bin":
        _set_state(user_id, "await_bin")
        _send(chat_id, t("ask_bin", lang))
    elif action == "media":
        _set_state(user_id, "await_media")
        _send(chat_id, t("ask_media", lang))
    elif action == "recent":
        _handle_recent(chat_id, user_id, lang)
    elif action == "lang":
        _send(chat_id, t("lang_pick", lang), reply_markup=_lang_keyboard())
    elif action == "help":
        _send(chat_id, t("help", lang), reply_markup=_menu_keyboard(lang))


def _handle_command(chat_id, user_id, text: str) -> None:
    lang = _lang(user_id)
    cmd = text.split()[0].lstrip("/").split("@")[0].lower()
    if cmd == "start":
        _set_state(user_id, "")
        _send(chat_id, t("start", lang), reply_markup=_menu_keyboard(lang))
    elif cmd == "help":
        _send(chat_id, t("help", lang), reply_markup=_menu_keyboard(lang))
    elif cmd in ("lang", "language", "til"):
        _send(chat_id, t("lang_pick", lang), reply_markup=_lang_keyboard())
    elif cmd == "stats":
        _handle_stats(chat_id, user_id, lang)
    elif cmd in ("status", "case"):
        parts = text.split(maxsplit=1)
        _handle_status(chat_id, user_id, parts[1] if len(parts) > 1 else "", lang)
    elif cmd in ("history", "recent"):
        _handle_recent(chat_id, user_id, lang)
    elif cmd == "feedback":
        parts = text.split()
        if len(parts) >= 3 and parts[2].lower() in ("correct", "wrong"):
            _store_feedback(user_id, parts[1], parts[2].lower())
            _send(chat_id, t("fb_thanks", lang), reply_markup=_menu_keyboard(lang))
        else:
            _send(chat_id, "`/feedback CASE-2026-0252 correct`")
    else:
        _send(chat_id, t("unknown", lang), reply_markup=_menu_keyboard(lang))


def _handle_message(msg: dict) -> None:
    chat = msg.get("chat", {})
    chat_id = chat.get("id")
    user_id = (msg.get("from") or {}).get("id", chat_id)
    if chat_id is None:
        return

    text = msg.get("text") or msg.get("caption") or ""
    lang = _lang(user_id)

    if text.startswith("/"):
        _handle_command(chat_id, user_id, text)
        return

    # Anti-abuse — operators / allow-listed testers bypass the daily + flood limits.
    if not _is_unlimited(user_id):
        if not _flood_ok(user_id):
            return
        if not _rate_ok(user_id):
            _send(chat_id, t("ratelimit", lang).format(lim=int(settings.citizen_daily_limit)),
                  reply_markup=_menu_keyboard(lang))
            return

    # 1) A tapped persistent-menu button (matched in any language).
    action = _button_action(text.strip())
    if action:
        _handle_button(chat_id, user_id, action, lang)
        return

    # 2) Media is always analysed directly (clears any pending state).
    if msg.get("photo"):
        _set_state(user_id, "")
        _handle_photo(chat_id, user_id, msg["photo"], lang)
        return
    media = (msg.get("video") or msg.get("animation") or msg.get("document")
             or msg.get("audio") or msg.get("voice"))
    if media:
        _set_state(user_id, "")
        kind = "video" if (msg.get("video") or msg.get("animation")) else "document"
        _handle_video(chat_id, user_id, media, kind, lang)
        return

    # 3) Guided state (after tapping a menu button).
    state = _get_state(user_id)
    if state == "await_bin":
        _set_state(user_id, "")
        _handle_bin(chat_id, user_id, text, lang)
        return
    if state == "await_url":
        _set_state(user_id, "")
        m = _URL_RE.search(text)
        _handle_url(chat_id, user_id, m.group(1) if m else text.strip(), lang)
        return

    # 4) Auto-detect from a plain message (direct send always works).
    if _URL_RE.search(text):
        _handle_url(chat_id, user_id, _URL_RE.search(text).group(1), lang)
    elif len(re.sub(r"\D", "", text)) == 12 and re.fullmatch(r"[\d\s]+", text.strip()):
        _handle_bin(chat_id, user_id, text, lang)
    elif len(text.strip()) >= 12:
        _handle_text(chat_id, user_id, text.strip(), lang)
    else:
        _send(chat_id, t("unknown", lang), reply_markup=_menu_keyboard(lang))


def _handle_update(upd: dict) -> None:
    if "callback_query" in upd:
        cq = upd["callback_query"]
        data = cq.get("data") or ""
        chat_id = (cq.get("message") or {}).get("chat", {}).get("id")
        user_id = (cq.get("from") or {}).get("id", chat_id)
        try:
            _api("answerCallbackQuery", callback_query_id=cq.get("id"))
        except Exception:  # noqa: BLE001
            pass
        if chat_id is None:
            return
        if data.startswith("lang:"):
            newlang = data.split(":", 1)[1]
            _set_lang(user_id, newlang)
            _send(chat_id, t("lang_set", newlang), reply_markup=_menu_keyboard(newlang))
        elif data.startswith("fb:"):
            bits = data.split(":", 2)
            verdict = "correct" if (len(bits) > 1 and bits[1] == "correct") else "wrong"
            case_id = bits[2] if len(bits) > 2 else ""
            _store_feedback(user_id, case_id if case_id != "-" else "", verdict)
            _send(chat_id, t("fb_thanks", _lang(user_id)))
        return
    msg = upd.get("message") or upd.get("edited_message")
    if msg:
        _handle_message(msg)


# ---------------------------------------------------------------------------
# Poll loop + lifecycle
# ---------------------------------------------------------------------------
def _poll_loop(stop_event: threading.Event) -> None:
    logger.info("citizen bot poll loop started")
    offset = 0
    # Drain backlog so a restart doesn't replay old messages (short poll, timeout=0).
    try:
        init = _api("getUpdates", http_timeout=20, offset=-1, timeout=0)
        if init.get("ok") and init.get("result"):
            offset = init["result"][-1]["update_id"] + 1
    except Exception:  # noqa: BLE001
        pass
    while not stop_event.is_set():
        try:
            # Telegram long-poll: server holds for up to 25s; give httpx 10s of slack.
            resp = _api("getUpdates", http_timeout=35, offset=offset, timeout=25,
                        allowed_updates=["message", "edited_message", "callback_query"])
        except Exception as exc:  # noqa: BLE001
            logger.info("getUpdates error: %s", str(exc)[:120])
            stop_event.wait(3)
            continue
        if not resp.get("ok"):
            stop_event.wait(3)
            continue
        for upd in resp.get("result", []):
            offset = upd["update_id"] + 1
            try:
                _handle_update(upd)
            except Exception:  # noqa: BLE001
                logger.exception("citizen bot update handler crashed")
    logger.info("citizen bot poll loop stopped")


def start_citizen_bot():
    """Start the bot in a daemon thread. Returns a (thread, stop_event) handle or None."""
    if not settings.citizen_bot_enabled:
        logger.info("citizen bot disabled (CITIZEN_BOT_ENABLED=false)")
        return None
    if not _token():
        logger.warning("citizen bot enabled but TELEGRAM_BOT_TOKEN missing — not started")
        return None
    stop_event = threading.Event()
    thread = threading.Thread(target=_poll_loop, args=(stop_event,),
                              name="citizen-telegram-bot", daemon=True)
    thread.start()
    logger.info("citizen bot started")
    return (thread, stop_event)


def stop_citizen_bot(handle) -> None:
    if not handle:
        return
    thread, stop_event = handle
    stop_event.set()

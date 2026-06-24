"""Explainable risk-scoring engine.

The engine combines five weighted signal channels (speech, OCR, visual,
metadata, network) into a single 0-100 risk score with an associated
confidence and a list of human-readable contributing factors.

The weights and keyword lexicons live here so that a real ML model can later
be swapped in behind the same ``score_case`` interface.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Fraud taxonomy
# ---------------------------------------------------------------------------
CATEGORIES = [
    "Investment Fraud",
    "Pyramid Scheme",
    "Illegal Gambling",
    "Crypto Scam",
    "Giveaway Scam",
]

CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "Investment Fraud": [
        "guaranteed profit", "guaranteed return", "risk free", "passive income",
        "double your money", "managed account", "forex signals",
        # RU
        "гарантированный доход", "гарантированная прибыль", "без риска", "пассивный доход",
        "удвоить депозит", "удвой депозит", "процент в день", "процентов в день", "в день",
        "форекс", "трейдинг", "инвестируй", "вложи", "доходность", "сигналы для торговли",
        # KK (Kazakh) — guarantee / risk-free investment-scam markers
        "кепілдік", "табыс кепілдігі", "100% табыс", "100% кіріс", "тәуекелсіз",
        "тәуекелсіз табыс", "кепілдендірілген табыс", "кепілдендірілген кіріс",
    ],
    "Pyramid Scheme": [
        "invite friends", "referral bonus", "build your team", "downline", "recruit",
        "matrix plan", "earn from your network",
        # RU
        "пригласи друзей", "приведи друга", "реферальная программа", "реферальный бонус",
        "реферал", "построй команду", "своя структура", "приглашай", "млм", "партнёрская программа",
        "заработок на приглашениях",
        # KK (Kazakh)
        "пирамидалық схема", "қаржылық пирамида", "пассивті табыс", "реферал бонус",
        "kaspi аударым табыс", "kaspi аударым", "жылдам байу", "достарыңды шақыр", "тегін ақша",
        # «Қора» интертеймэнт deposit-pyramid pattern (operator-confirmed 2026-06-22):
        # "вложи 2000-3000₸ → получи 140.000₸", fake balance top-ups, registration bonuses.
        "вложи", "пополнение", "пополни", "доступно к выводу", "доступно", "бонус за регистрацию",
        # KK — deposit-pyramid / investment lexicon
        "бонус ал", "ақша табу", "жаңа аккаунт аш", "есе шығару", "есе шығар", "салым сал",
        "тіркел бонус", "ақша салу", "ақша сал", "теңге сал", "инвестиция", "кіріс",
        "табыс кепілдік", "кіріс кепілдік", "ақша көбейт", "пайда көбейт",
        # "Halal/business" fronts seen in AFM reports
        "zhana business", "murabaha trade", "халяль инвестиции", "halal finance",
        "зайнаб халал", "гарантированный доход",
    ],
    "Illegal Gambling": [
        "casino", "roulette", "betting", "jackpot", "free spins", "aviator",
        "predictor app", "win every round",
        # RU
        "казино", "рулетка", "ставки", "ставка", "джекпот", "фриспины", "бесплатные вращения",
        "авиатор", "предиктор", "выигрывай каждый раунд", "беттинг", "букмекер", "выигрыш",
        # KK (Kazakh) — gambling/betting lexicon (mixed KZ-RU TikTok/Reels speech)
        "ұтыс", "бонус", "тіркелу бонусы", "ойын автоматы", "ұтып ал", "лотерея",
        "ставка жаса", "ставка жаса!", "ақша ұту", "ақша ұтып ал", "комбинация",
        "ұтымды комбинация", "жеңіс комбинация", "мың теңге", "тегін бонус", "тіркел",
        "ойна", "жеңіс", "жеңіске жет", "ұтыс кепілдік", "фишка",
        # KZ casino brands seen in AFM reports
        "pinco", "pinco casino", "1win", "melbet", "slotica", "nomad casino",
        "superboss", "vulkan royal", "olymp casino", "mostbet",
        # Influencer promo signals
        "промокод", "promo", "personal promo", "по ссылке ниже", "регистрируйся",
        "получи бонус",
        # Crash-games + on-screen casino UI text (the Aviator-screenshot class of evidence)
        "aviator", "авиатор", "lucky jet", "lucky jet", "spribe", "краш-игра", "краш игра",
        "играть на деньги", "все ставки", "ставка usd", "вывести", "вывод средств",
        "fun mode", "демо игры", "демо-игры", "режим демо", "множитель", "коэффициент",
        "ойнау", "ставка тігу", "ұту",
    ],
    "Crypto Scam": [
        "airdrop", "send eth", "send btc", "wallet connect", "1000x token", "presale",
        "claim your tokens", "elon giveaway",
        # RU
        "airdrop", "раздача токенов", "пресейл", "подключи кошелёк", "подключите кошелёк",
        "переведи eth", "переведи btc", "переведи usdt", "отправь крипту", "забери токены",
        "иксы", "x1000", "криптораздача", "удвоим крипту",
    ],
    "Giveaway Scam": [
        "free giveaway", "first 100 winners", "claim your prize", "verify your wallet",
        "send to receive", "limited spots",
        # RU
        "розыгрыш", "бесплатная раздача", "первым 100", "первым ста", "забери приз",
        "получи приз", "подтверди кошелёк", "подтвердите кошелёк", "ограниченное количество",
        "места ограничены", "успей забрать", "отправь чтобы получить",
        # Advance-fee (предоплата за вывод/получение) — §4
        "pay a fee to withdraw", "withdrawal fee", "release fee", "processing fee",
        "tax to withdraw", "advance payment", "prepayment required",
        "комиссия за вывод", "оплати комиссию", "оплатите комиссию", "плата за вывод",
        "предоплата", "внеси предоплату", "налог на вывод", "оплати налог",
        "сначала оплати", "оплати доставку приза", "страховой взнос для вывода",
        # KK (Kazakh) — urgency / scarcity giveaway markers
        "шектеулі орын", "орын шектеулі", "бүгін ғана", "тек бүгін", "жылдам бол",
        "асығыңыз", "тегін ұтыс", "сыйлық ал",
    ],
}

# Influencers with confirmed AFM/MVD gambling-promotion charges/fines. Content that
# references their handle gets a fixed risk bump (applied in create_video_case).
KNOWN_RISKY_HANDLES = [
    "@qais_arr", "@niko_nett", "@oomariko_", "@baller_shymside", "@nurgazy_toktarov",
]


def known_handle_boost(text: str) -> tuple[float, list[str]]:
    """+15 risk points if ``text`` references a known charged/fined KZ influencer.

    Returns ``(boost_points, matched_handles)``. Matches the ``@handle`` form
    (case-insensitive) to avoid false positives on bare substrings.
    """
    lowered = (text or "").lower()
    matched = [h for h in KNOWN_RISKY_HANDLES if h.lower() in lowered]
    return (15.0 if matched else 0.0, matched)


# Link shorteners hide the destination of a fraud funnel (the «Қора» pyramid pushes
# shorturl.at links). Their presence in collected content is itself a risk signal.
SHORTENER_DOMAINS = [
    "shorturl.at", "bit.ly", "tinyurl.com", "cutt.ly", "t.co", "goo.gl",
    "is.gd", "clck.ru", "vk.cc", "rb.gy", "tiny.cc", "ow.ly", "rebrand.ly",
]


def shortener_boost(text: str) -> tuple[float, list[str]]:
    """+10 risk points if ``text`` contains a known URL-shortener link.

    Returns ``(boost_points, matched_domains)``. Shortened links are a recurring
    obfuscation in KZ deposit-pyramid/gambling funnels (e.g. «Қора» shorturl.at).
    """
    lowered = (text or "").lower()
    matched = [d for d in SHORTENER_DOMAINS if d in lowered]
    return (10.0 if matched else 0.0, matched)


# Unambiguous, high-signal terms — one of these alone justifies a gambling/fraud floor
# (e.g. a casino game name or bookmaker brand visible in a screenshot).
_STRONG_TERMS = [
    "aviator", "авиатор", "lucky jet", "spribe", "1xbet", "1 xbet", "mostbet", "melbet",
    "1win", "1 win", "pin-up", "pinco", "betano", "olimpbet", "leonbet", "parimatch",
    "играть на деньги", "ставка usd", "вывести деньги",
    # KK (Kazakh) — unambiguous gambling actions (force the Illegal Gambling floor)
    "ставка жаса", "ақша ұту", "ұтыс кепілдік", "ұтымды комбинация",
]

# Crash-game multipliers like 4.06x / 2.25x / 1.51х (latin x and Cyrillic х).
_MULTIPLIER_RE = re.compile(r"\b\d+[.,]?\d*\s*[xх]\b", re.IGNORECASE)


def lexical_floor(text: str) -> tuple[float, str, list[str]]:
    """Conservative risk FLOOR derived purely from raw text (OCR/transcript) keywords.

    Guarantees an obvious casino/fraud screenshot is never scored 0% when the vision LLM
    hallucinates or both vision providers fail. Returns ``(risk, category, matched_terms)``.
    Deliberately requires either a STRONG term / ≥2 crash-multipliers, or ≥2 distinct
    category keywords, so a single incidental word does not over-flag benign content.
    """
    low = (text or "").lower()
    if not low.strip():
        return (0.0, "", [])
    matched: set[str] = set()
    for kws in CATEGORY_KEYWORDS.values():
        for k in kws:
            if k in low:
                matched.add(k)
    strong = [t for t in _STRONG_TERMS if t in low]
    multipliers = _MULTIPLIER_RE.findall(low)

    risk = 0.0
    category = ""
    if strong or len(multipliers) >= 2:
        risk = 85.0
        category = "Illegal Gambling"
    elif len(matched) >= 3:
        risk = 78.0
    elif len(matched) >= 2:
        risk = 62.0
    if matched and not category:
        category = detect_category(text)[0]
    return (round(risk, 1), category, sorted(matched | set(strong)))

# Channel weights (sum = 1.0)
WEIGHTS = {
    "speech": 0.24,
    "audio": 0.12,   # §11 — отдельный аудио-канал (акустические маркеры / речь из ASR)
    "ocr": 0.18,
    "visual": 0.14,
    "metadata": 0.12,
    "network": 0.20,
}

# Runtime override (editable from the UI, persisted in AppSetting). Defaults to
# WEIGHTS; score_case uses this when no explicit weights are passed, so analyst
# tuning applies to all new scoring without changing call sites.
_RUNTIME_WEIGHTS = dict(WEIGHTS)


def set_runtime_weights(w: dict) -> dict:
    for k, v in (w or {}).items():
        if k in WEIGHTS:
            try:
                _RUNTIME_WEIGHTS[k] = float(v)
            except (TypeError, ValueError):
                pass
    return dict(_RUNTIME_WEIGHTS)


def active_weights() -> dict:
    return dict(_RUNTIME_WEIGHTS)

SEVERITY_BANDS = [
    (85, "critical"),
    (70, "high"),
    (45, "medium"),
    (0, "low"),
]


@dataclass
class RiskResult:
    score: float
    confidence: float
    category: str
    severity: str
    priority: str
    breakdown: dict[str, float]
    factors: list[dict] = field(default_factory=list)


def severity_for(score: float) -> str:
    for threshold, label in SEVERITY_BANDS:
        if score >= threshold:
            return label
    return "low"


def priority_for(score: float) -> str:
    if score >= 85:
        return "P1"
    if score >= 70:
        return "P2"
    if score >= 45:
        return "P3"
    return "P4"


def detect_category(text: str) -> tuple[str, dict[str, int]]:
    """Return the best-matching fraud category and per-category hit counts."""
    lowered = text.lower()
    hits: dict[str, int] = {}
    for category, keywords in CATEGORY_KEYWORDS.items():
        count = sum(1 for kw in keywords if kw in lowered)
        hits[category] = count
    best = max(hits, key=lambda c: hits[c])
    if hits[best] == 0:
        best = "Investment Fraud"
    return best, hits


def score_case(
    *,
    speech_signal: float,
    ocr_signal: float,
    visual_signal: float,
    metadata_signal: float,
    network_signal: float,
    category: str,
    matched_keywords: list[str],
    entity_count: int,
    audio_signal: float = 0.0,
    weights: dict | None = None,
) -> RiskResult:
    """Combine channel signals (each 0-100) into an explainable risk score.

    ``weights`` lets callers override the default channel weights (e.g. analyst
    tuning persisted in AppSetting); falls back to the module WEIGHTS.
    """
    base = weights if weights is not None else _RUNTIME_WEIGHTS
    w = {**WEIGHTS, **base}
    breakdown = {
        "speech": round(speech_signal, 1),
        "audio": round(audio_signal, 1),
        "ocr": round(ocr_signal, 1),
        "visual": round(visual_signal, 1),
        "metadata": round(metadata_signal, 1),
        "network": round(network_signal, 1),
    }

    score = (
        speech_signal * w["speech"]
        + audio_signal * w.get("audio", 0.0)
        + ocr_signal * w["ocr"]
        + visual_signal * w["visual"]
        + metadata_signal * w["metadata"]
        + network_signal * w["network"]
    )

    # §11 — «количество обнаруженных признаков»: корроборация по нескольким
    # независимым каналам повышает риск (мультимодальное подтверждение).
    active_channels = sum(1 for v in breakdown.values() if v >= 40)
    corroboration_bonus = max(0, active_channels - 2) * 3.0  # до +12 при 6 каналах
    score = max(0.0, min(100.0, score + corroboration_bonus))

    confidence = 45 + active_channels * 8 + min(entity_count, 5) * 2
    confidence = max(30.0, min(99.0, confidence))

    factors: list[dict] = []
    if matched_keywords:
        factors.append(
            {
                "channel": "speech",
                "weight": "high",
                "detail": f"Обнаружены высокорисковые фразы: {', '.join(matched_keywords[:4])}",
            }
        )
    if ocr_signal >= 60:
        factors.append(
            {
                "channel": "ocr",
                "weight": "high",
                "detail": "Текстовые наложения на экране обещают гарантированный доход и указывают контактные каналы.",
            }
        )
    if visual_signal >= 55:
        factors.append(
            {
                "channel": "visual",
                "weight": "medium",
                "detail": "В кадре присутствует образность гэмблинга, роскоши или криптовалют.",
            }
        )
    if network_signal >= 55:
        factors.append(
            {
                "channel": "network",
                "weight": "high",
                "detail": "Аккаунт связан с известной скоординированной сетью продвижения.",
            }
        )
    if metadata_signal >= 50:
        factors.append(
            {
                "channel": "metadata",
                "weight": "low",
                "detail": "Темп публикаций и показатели вовлечённости аномальны для возраста аккаунта.",
            }
        )
    if entity_count:
        factors.append(
            {
                "channel": "network",
                "weight": "medium",
                "detail": f"Извлечено контактных/финансовых сущностей: {entity_count}.",
            }
        )
    if audio_signal >= 55:
        factors.append(
            {
                "channel": "audio",
                "weight": "medium",
                "detail": "В аудиодорожке — призывы к участию / обещания дохода / инструкции по регистрации.",
            }
        )
    if corroboration_bonus > 0:
        factors.append(
            {
                "channel": "fusion",
                "weight": "high" if corroboration_bonus >= 9 else "medium",
                "detail": f"Признаки подтверждены сразу по {active_channels} каналам — мультимодальное совпадение.",
            }
        )

    return RiskResult(
        score=round(score, 1),
        confidence=round(confidence, 1),
        category=category,
        severity=severity_for(score),
        priority=priority_for(score),
        breakdown=breakdown,
        factors=factors,
    )

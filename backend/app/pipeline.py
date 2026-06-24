"""AI analysis pipeline.

    Video → Speech Extraction → Whisper (ASR) → OCR → Visual Detection
          → Entity Extraction → Risk Engine → Case Generation

Each stage is implemented as a discrete function with a typed input/output so a
real model (Whisper, a YOLO-style detector, an NER model, an LLM) can be dropped
in later without touching the orchestration.  The default implementations are
deterministic heuristic mocks driven by the seeded transcript / metadata.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field

from app.patterns import match_indicators
from app.risk_engine import CATEGORY_KEYWORDS, detect_category, score_case

# ---------------------------------------------------------------------------
# Entity extraction patterns
# ---------------------------------------------------------------------------
ENTITY_PATTERNS = {
    "telegram": re.compile(r"(?:t\.me/|@)([A-Za-z][A-Za-z0-9_]{3,})"),
    "website": re.compile(r"((?:https?://)?(?:www\.)?[a-z0-9-]+\.(?:io|net|com|xyz|app|club|vip)(?:/\S*)?)", re.I),
    "email": re.compile(r"([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})"),
    "phone": re.compile(r"(\+\d{1,3}[\s-]?\d{3,}[\s-]?\d{3,}[\s-]?\d{0,4})"),
    "wallet": re.compile(r"\b(0x[a-fA-F0-9]{40}|bc1[a-z0-9]{20,}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})\b"),
}

OBJECT_LIBRARY = {
    "Illegal Gambling": ["Casino", "Roulette Wheel", "Slot Machine", "Stacked Chips", "Aviator UI"],
    "Crypto Scam": ["Crypto Logos", "Trading Chart", "Hardware Wallet", "QR Code", "Ethereum Logo"],
    "Investment Fraud": ["Luxury Car", "Cash Stacks", "Trading Terminal", "Private Jet", "Rolex Watch"],
    "Pyramid Scheme": ["Team Hierarchy Chart", "Cash Stacks", "Seminar Stage", "Handshake", "Growth Arrow"],
    "Giveaway Scam": ["QR Code", "Gift Box", "Countdown Timer", "Verified Badge", "Crypto Logos"],
}


@dataclass
class StageOutput:
    name: str
    status: str = "ok"
    detail: str = ""


@dataclass
class AnalysisResult:
    transcript: str
    timeline: list[dict] = field(default_factory=list)
    ocr_evidence: list[dict] = field(default_factory=list)
    detected_objects: list[dict] = field(default_factory=list)
    entities: list[dict] = field(default_factory=list)
    category: str = ""
    risk_score: float = 0.0
    confidence: float = 0.0
    severity: str = "low"
    priority: str = "P4"
    breakdown: dict = field(default_factory=dict)
    risk_factors: list[dict] = field(default_factory=list)
    summary: str = ""
    verdict: str = ""
    recommendations: list[str] = field(default_factory=list)
    stages: list[dict] = field(default_factory=list)
    subtitles: list[dict] = field(default_factory=list)
    audio_markers: list[dict] = field(default_factory=list)
    indicators: list[dict] = field(default_factory=list)


def _seed_float(key: str, lo: float, hi: float) -> float:
    """Deterministic pseudo-random float in [lo, hi] derived from a key."""
    h = int(hashlib.sha256(key.encode()).hexdigest(), 16)
    return lo + (h % 10_000) / 10_000 * (hi - lo)


# ---------------------------------------------------------------------------
# Stage 1-2: Speech extraction + ASR (mocked — transcript supplied upstream)
# ---------------------------------------------------------------------------
def transcribe(video: dict) -> str:
    return video.get("transcript", "")


# ---------------------------------------------------------------------------
# Build a timeline of high-signal phrases from the transcript
# ---------------------------------------------------------------------------
def build_timeline(transcript: str, duration: int) -> list[dict]:
    sentences = [s.strip() for s in re.split(r"[.!?\n]", transcript) if s.strip()]
    timeline: list[dict] = []
    if not sentences:
        return timeline
    step = max(3, duration // max(len(sentences), 1))
    flag_terms = {kw for kws in CATEGORY_KEYWORDS.values() for kw in kws}
    for idx, sentence in enumerate(sentences):
        ts = min(duration, 4 + idx * step)
        lowered = sentence.lower()
        flagged = any(term in lowered for term in flag_terms)
        timeline.append(
            {
                "timestamp": ts,
                "label": f"{ts // 60:02d}:{ts % 60:02d}",
                "text": sentence[:80],
                "flagged": flagged,
            }
        )
    return timeline[:8]


# ---------------------------------------------------------------------------
# Stage 3: OCR (mock overlay text)
# ---------------------------------------------------------------------------
OCR_BANK = {
    "Illegal Gambling": ["WIN EVERY ROUND", "100% PAYOUT", "JOIN TELEGRAM", "FREE SPINS x50"],
    "Crypto Scam": ["CLAIM 5 ETH", "CONNECT WALLET", "PRESALE LIVE", "1000x GUARANTEED"],
    "Investment Fraud": ["20% DAILY", "RISK FREE", "GUARANTEED PROFIT", "VIP SIGNALS"],
    "Pyramid Scheme": ["INVITE & EARN", "BUILD YOUR TEAM", "REFERRAL BONUS", "GO PRO TODAY"],
    "Giveaway Scam": ["FIRST 100 WINNERS", "VERIFY WALLET", "LIMITED SPOTS", "CLAIM PRIZE"],
}


def run_ocr(category: str, key: str) -> list[dict]:
    bank = OCR_BANK.get(category, OCR_BANK["Investment Fraud"])
    out = []
    for i, text in enumerate(bank):
        conf = round(_seed_float(f"{key}-ocr-{i}", 0.78, 0.99), 2)
        out.append({"text": text, "confidence": conf, "frame": 4 + i * 7})
    return out


# ---------------------------------------------------------------------------
# Stage 4: Visual detection (mock objects)
# ---------------------------------------------------------------------------
def detect_objects(category: str, key: str) -> list[dict]:
    objs = OBJECT_LIBRARY.get(category, OBJECT_LIBRARY["Investment Fraud"])
    return [
        {"label": o, "confidence": round(_seed_float(f"{key}-obj-{i}", 0.7, 0.98), 2)}
        for i, o in enumerate(objs)
    ]


# ---------------------------------------------------------------------------
# Subtitle track (burned-in captions) + audio markers
# ---------------------------------------------------------------------------
AUDIO_BANK = {
    "Illegal Gambling": [
        ("Hype voiceover", "Energetic, fast-paced narration urging immediate play"),
        ("Casino SFX bed", "Looping slot-machine / coin-drop sound effects"),
        ("Synthetic excitement", "Artificially boosted crowd cheering"),
    ],
    "Crypto Scam": [
        ("Urgent tone", "Countdown / scarcity language in voiceover"),
        ("AI voice clone", "Low-variance synthetic narration (possible deepfake)"),
        ("Trading alert SFX", "Notification 'cha-ching' overlays"),
    ],
    "Investment Fraud": [
        ("Authoritative tone", "Calm 'mentor' narration projecting credibility"),
        ("Luxury ambience", "Engine revs / champagne pour foley"),
        ("Pressure cadence", "Accelerating speech rate near call-to-action"),
    ],
    "Pyramid Scheme": [
        ("Motivational speech", "Seminar-style hype and applause"),
        ("Call-and-response", "Audience repetition cues"),
        ("Success-story testimonial", "Voiceover claiming life change"),
    ],
    "Giveaway Scam": [
        ("Robotic narration", "Text-to-speech voiceover"),
        ("Urgency stinger", "Repeated 'limited time' audio cue"),
        ("Notification SFX", "Fake DM / claim sound effects"),
    ],
}


def build_subtitles(transcript: str, duration: int) -> list[dict]:
    words = transcript.split()
    if not words:
        return []
    chunks: list[list[str]] = []
    for i in range(0, len(words), 7):
        chunks.append(words[i : i + 7])
    step = max(2, duration // max(len(chunks), 1))
    out = []
    for i, ch in enumerate(chunks[:10]):
        ts = min(duration, 2 + i * step)
        out.append(
            {"timestamp": ts, "label": f"{ts // 60:02d}:{ts % 60:02d}", "text": " ".join(ch)}
        )
    return out


def detect_audio_markers(category: str, key: str) -> list[dict]:
    bank = AUDIO_BANK.get(category, AUDIO_BANK["Investment Fraud"])
    return [
        {"label": label, "detail": detail, "confidence": round(_seed_float(f"{key}-au-{i}", 0.62, 0.95), 2)}
        for i, (label, detail) in enumerate(bank)
    ]


# ---------------------------------------------------------------------------
# Stage 5: Entity extraction
# ---------------------------------------------------------------------------
def _regex_entities(text: str) -> list[dict]:
    found: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for etype, pattern in ENTITY_PATTERNS.items():
        for match in pattern.findall(text):
            value = match if isinstance(match, str) else match[0]
            value = value.strip().strip(".,")
            if not value:
                continue
            key = (etype, value.lower())
            if key in seen:
                continue
            seen.add(key)
            found.append({"type": etype, "value": value})
    return found


def extract_entities(text: str) -> list[dict]:
    """Entity extraction.

    Delegates to the REAL NER provider (spaCy + validated regex + optional LLM,
    see app/providers/ner.py) when available, falling back to the built-in
    heuristic regex extractor otherwise. Output shape stays {type, value, ...}.
    """
    try:
        from app.providers import ner

        ents = ner.extract_entities(text)
        if ents:
            # Normalise to the {type, value} contract the rest of the pipeline uses.
            return [{"type": e["type"], "value": e["value"], **{k: v for k, v in e.items()
                     if k not in ("type", "value")}} for e in ents]
    except Exception:  # noqa: BLE001 — never let extraction break analysis
        pass
    return _regex_entities(text)


# ---------------------------------------------------------------------------
# Stage 6-7: Risk engine + case generation
# ---------------------------------------------------------------------------
def analyze(video: dict, *, network_signal: float | None = None) -> AnalysisResult:
    key = video.get("id", video.get("title", "v"))
    transcript = transcribe(video)
    duration = int(video.get("duration_seconds", 45) or 45)

    category, hits = detect_category(transcript)
    matched = [kw for kw in CATEGORY_KEYWORDS[category] if kw in transcript.lower()]

    timeline = build_timeline(transcript, duration)
    ocr = run_ocr(category, key)
    objects = detect_objects(category, key)
    entities = extract_entities(transcript)
    subtitles = build_subtitles(transcript, duration)
    audio_markers = detect_audio_markers(category, key)
    indicators = match_indicators(transcript)

    # Derive channel signals from detections (deterministic).
    speech = min(100, 35 + len(matched) * 16 + _seed_float(f"{key}-sp", 0, 12))
    ocr_sig = min(100, 40 + len(ocr) * 9 + _seed_float(f"{key}-oc", 0, 10))
    visual = min(100, 30 + len(objects) * 8 + _seed_float(f"{key}-vi", 0, 14))
    metadata = min(100, 25 + _seed_float(f"{key}-md", 0, 55))
    # §11 — отдельный аудио-канал: акустические маркеры + спорные фразы в речи.
    audio = min(100, 22 + len(audio_markers) * 13 + len(matched) * 6 + _seed_float(f"{key}-au", 0, 10))
    network = network_signal if network_signal is not None else _seed_float(f"{key}-nw", 20, 95)

    result = score_case(
        speech_signal=speech,
        audio_signal=audio,
        ocr_signal=ocr_sig,
        visual_signal=visual,
        metadata_signal=metadata,
        network_signal=network,
        category=category,
        matched_keywords=matched,
        entity_count=len(entities),
    )

    summary, verdict, recs = generate_narrative(
        category=category,
        result_score=result.score,
        severity=result.severity,
        matched=matched,
        entities=entities,
        objects=objects,
        author=video.get("author", "the account"),
        views=video.get("views", 0),
    )

    stages = [
        asdict(StageOutput("Speech Extraction", detail="Audio track demuxed")),
        asdict(StageOutput("Whisper ASR", detail=f"{len(transcript.split())} tokens transcribed")),
        asdict(StageOutput("Audio Analysis", detail=f"{len(audio_markers)} acoustic markers")),
        asdict(StageOutput("Subtitle OCR", detail=f"{len(subtitles)} caption lines")),
        asdict(StageOutput("Frame OCR", detail=f"{len(ocr)} text overlays")),
        asdict(StageOutput("Visual Detection", detail=f"{len(objects)} objects")),
        asdict(StageOutput("Entity Extraction", detail=f"{len(entities)} entities")),
        asdict(StageOutput("Pattern Matching", detail=f"{len(indicators)} indicators")),
        asdict(StageOutput("Risk Engine", detail=f"score {result.score}")),
        asdict(StageOutput("Case Generation", detail="case drafted")),
    ]

    return AnalysisResult(
        transcript=transcript,
        timeline=timeline,
        ocr_evidence=ocr,
        detected_objects=objects,
        entities=entities,
        category=category,
        risk_score=result.score,
        confidence=result.confidence,
        severity=result.severity,
        priority=result.priority,
        breakdown=result.breakdown,
        risk_factors=result.factors,
        summary=summary,
        verdict=verdict,
        recommendations=recs,
        stages=stages,
        subtitles=subtitles,
        audio_markers=audio_markers,
        indicators=indicators,
    )


CATEGORY_RU = {
    "Investment Fraud": "инвестиционное мошенничество",
    "Pyramid Scheme": "финансовая пирамида",
    "Illegal Gambling": "нелегальный гэмблинг",
    "Crypto Scam": "криптомошенничество",
    "Giveaway Scam": "мошеннический розыгрыш",
}
SEVERITY_RU = {"critical": "критический", "high": "высокий", "medium": "средний", "low": "низкий"}
ENTITY_RU = {"telegram": "Telegram", "website": "сайт", "wallet": "криптокошелёк",
             "phone": "телефон", "email": "email"}


def generate_narrative(
    *, category, result_score, severity, matched, entities, objects, author, views
) -> tuple[str, str, list[str]]:
    cat_ru = CATEGORY_RU.get(category, category.lower())
    sev_ru = SEVERITY_RU.get(severity, severity)
    ent_types = sorted({e["type"] for e in entities})
    ent_str = ", ".join(ENTITY_RU.get(t, t) for t in ent_types) if ent_types else "прямые контактные сущности не обнаружены"
    obj_str = ", ".join(o["label"] for o in objects[:3])

    summary = (
        f"Видео демонстрирует выраженные признаки категории «{cat_ru}». "
        f"Автоматический анализ выявил рекламную риторику"
        + (f" (в том числе «{matched[0]}»)" if matched else "")
        + f", подкреплённую визуальными образами на экране ({obj_str}). "
        f"Извлечённые разведданные: {ent_str}. "
        f"При оценочном охвате {views:,} просмотров контент несёт {sev_ru} риск для пользователей."
    )

    verdict = (
        f"ВЕРДИКТ: {sev_ru.upper()} РИСК — «{cat_ru}». "
        f"Сочетание речевых, текстовых (OCR) и визуальных сигналов указывает на преднамеренную "
        f"схему вовлечения. Аккаунт ({author}) направляет зрителей в сторонние каналы для завершения "
        f"мошеннической воронки — характерный признак организованных операций категории «{cat_ru}». "
        f"Классификация подтверждается доказательствами сразу по нескольким каналам обнаружения."
    )

    recs = [
        f"Передать {'аналитику финансовой разведки 2-го уровня' if result_score >= 70 else 'в очередь мониторинга'} для ручной проверки.",
        "Направить запрос на блокировку и сохранение доказательств хостинг-платформе.",
        "Сверить извлечённые сущности со списками санкций и базами известных мошеннических схем.",
    ]
    if "wallet" in ent_types:
        recs.append("Передать адреса кошельков в on-chain аналитику для атрибуции кластера.")
    if "telegram" in ent_types:
        recs.append("Развернуть скрытый сбор по связанным Telegram-каналам для картирования сети.")
    if result_score >= 85:
        recs.append("Уведомить регулятора-партнёра — паттерн соответствует критериям скоординированного вреда.")
    return summary, verdict, recs

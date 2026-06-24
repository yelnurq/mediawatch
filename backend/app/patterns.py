"""Detection pattern / indicator catalog.

A curated library of the behavioural and linguistic patterns the platform looks
for, grouped by fraud category. Each pattern has an id, the channel it surfaces
on, a severity weight and example phrases. ``match_indicators`` returns the
patterns triggered by a given transcript so cases can cite the exact indicators
that fired — supporting the "explainable risk" requirement.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
CUSTOM_PATTERNS_PATH = DATA_DIR / "custom_patterns.json"

PATTERNS: list[dict] = [
    {
        "id": "unlicensed_casino",
        "name": "Unlicensed Casino Promotion",
        "category": "Illegal Gambling",
        "channel": "visual",
        "severity": "high",
        "description": "Promotion of casino / roulette / slots with no licence disclosure.",
        "phrases": ["casino", "roulette", "slot machine", "free spins", "jackpot",
                    "казино", "рулетка", "слот", "фриспины", "джекпот", "ставки"],
    },
    {
        "id": "crash_predictor",
        "name": "Crash-Game Predictor",
        "category": "Illegal Gambling",
        "channel": "speech",
        "severity": "high",
        "description": "Claims to predict crash-game outcomes (Aviator-style) to guarantee wins.",
        "phrases": ["aviator", "predictor app", "win every round", "100% payout",
                    "авиатор", "предиктор", "выигрывай каждый раунд", "100% выплата"],
    },
    {
        "id": "guaranteed_income",
        "name": "Guaranteed Income Claim",
        "category": "Investment Fraud",
        "channel": "speech",
        "severity": "critical",
        "description": "Promises fixed or guaranteed returns with 'no risk'.",
        "phrases": ["guaranteed profit", "guaranteed return", "risk free", "20% daily", "passive income",
                    "гарантированный доход", "гарантированная прибыль", "без риска",
                    "процент в день", "процентов в день", "пассивный доход", "удвоить депозит"],
    },
    {
        "id": "aggressive_invest_call",
        "name": "Aggressive Investment Call-to-Action",
        "category": "Investment Fraud",
        "channel": "speech",
        "severity": "medium",
        "description": "High-pressure urgency to deposit funds immediately.",
        "phrases": ["wire your deposit", "limited seats", "dm the word", "start today", "vip signals",
                    "внеси депозит", "места ограничены", "пиши в личку", "начни сегодня",
                    "vip сигналы", "успей", "не упусти"],
    },
    {
        "id": "referral_recruitment",
        "name": "Referral / Recruitment Scheme",
        "category": "Pyramid Scheme",
        "channel": "speech",
        "severity": "high",
        "description": "Earnings tied to recruiting others (downline / matrix).",
        "phrases": ["invite friends", "build your team", "referral bonus", "downline", "recruit", "matrix plan",
                    "пригласи друзей", "построй команду", "реферальный бонус", "реферал",
                    "приглашай", "своя структура", "млм"],
    },
    {
        "id": "wallet_solicitation",
        "name": "Crypto Wallet Solicitation",
        "category": "Crypto Scam",
        "channel": "network",
        "severity": "critical",
        "description": "Directs viewers to send crypto to an address to 'double' funds.",
        "phrases": ["send eth", "send btc", "connect wallet", "claim your tokens", "presale", "1000x token",
                    "переведи eth", "переведи btc", "переведи usdt", "подключи кошелёк",
                    "забери токены", "пресейл", "раздача токенов", "отправь крипту"],
    },
    {
        "id": "impersonation_giveaway",
        "name": "Impersonation Giveaway",
        "category": "Giveaway Scam",
        "channel": "ocr",
        "severity": "high",
        "description": "Fake celebrity/brand giveaway requiring a fee or wallet verification.",
        "phrases": ["elon giveaway", "first 100 winners", "verify your wallet", "send to receive", "claim your prize",
                    "розыгрыш", "первым 100", "первым ста", "подтверди кошелёк",
                    "отправь чтобы получить", "забери приз", "получи приз"],
    },
    {
        "id": "offplatform_funnel",
        "name": "Off-Platform Funnel",
        "category": "Investment Fraud",
        "channel": "network",
        "severity": "medium",
        "description": "Pushes the audience to Telegram / external sites to complete the scam.",
        "phrases": ["join telegram", "t.me/", "join my vip group", "official channel", "mirror site",
                    "пиши в telegram", "пиши в телеграм", "переходи в телеграм", "вступай в группу",
                    "официальный канал", "ссылка в описании", "переходи по ссылке"],
    },
]


def _clean_pattern(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    phrases = raw.get("phrases") or []
    if isinstance(phrases, str):
        phrases = [p.strip() for p in re.split(r"[,;\n]", phrases) if p.strip()]
    phrases = [str(p).strip() for p in phrases if str(p).strip()]
    name = str(raw.get("name") or "").strip()
    if not name or not phrases:
        return None
    pid = str(raw.get("id") or "").strip() or re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return {
        "id": pid[:80],
        "name": name[:140],
        "category": str(raw.get("category") or "Investment Fraud").strip(),
        "channel": str(raw.get("channel") or "speech").strip(),
        "severity": str(raw.get("severity") or "medium").strip(),
        "description": str(raw.get("description") or "").strip(),
        "phrases": phrases[:50],
        "custom": bool(raw.get("custom", True)),
    }


def load_custom_patterns() -> list[dict]:
    try:
        if not CUSTOM_PATTERNS_PATH.exists():
            return []
        data = json.loads(CUSTOM_PATTERNS_PATH.read_text(encoding="utf-8"))
        return [p for p in (_clean_pattern(x) for x in data) if p]
    except Exception:
        return []


def save_custom_patterns(patterns: list[dict]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cleaned = [p for p in (_clean_pattern(x) for x in patterns) if p]
    CUSTOM_PATTERNS_PATH.write_text(
        json.dumps(cleaned, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def all_patterns() -> list[dict]:
    return PATTERNS + load_custom_patterns()


PATTERN_BY_ID = {p["id"]: p for p in all_patterns()}


def match_indicators(text: str) -> list[dict]:
    """Return the patterns whose phrases appear in the text, with matched phrases."""
    lowered = text.lower()
    hits: list[dict] = []
    for p in all_patterns():
        matched = [ph for ph in p["phrases"] if ph in lowered]
        if matched:
            hits.append(
                {
                    "id": p["id"],
                    "name": p["name"],
                    "category": p["category"],
                    "channel": p["channel"],
                    "severity": p["severity"],
                    "matched_phrases": matched,
                }
            )
    return hits

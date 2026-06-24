"""Detection pattern / indicator catalog.

A curated library of the behavioural and linguistic patterns the platform looks
for, grouped by fraud category. Each pattern has an id, the channel it surfaces
on, a severity weight and example phrases. ``match_indicators`` returns the
patterns triggered by a given transcript so cases can cite the exact indicators
that fired — supporting the "explainable risk" requirement.
"""
from __future__ import annotations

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

PATTERN_BY_ID = {p["id"]: p for p in PATTERNS}


def match_indicators(text: str) -> list[dict]:
    """Return the patterns whose phrases appear in the text, with matched phrases."""
    lowered = text.lower()
    hits: list[dict] = []
    for p in PATTERNS:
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

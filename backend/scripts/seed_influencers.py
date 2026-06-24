"""Seed Kazakhstan influencer watchlist accounts + known fraud Telegram bot entities.

Idempotent: re-running updates existing rows. Run inside the backend container:

    docker compose exec backend python -m scripts.seed_influencers

Seeded influencers appear as isolated "influencer" watch-nodes in the graph until
collected content posts as / mentions them — then create_video_case() links them
to the resulting case automatically (kind='influencer_link' ActivityEvent).
"""
from __future__ import annotations

import sys

# CONFIRMED SUSPICIOUS (pre-labelled high risk) + LARGE REACH (monitoring only).
INFLUENCERS = [
    dict(username="qais_arr", platform="instagram", display_name="Kaysar Kamza",
         followers=2_400_000, avg_risk=85.0,
         notes="Official charges: Pinco Casino promo. AFM + MVD confirmed."),
    dict(username="niko_nett", platform="instagram", display_name="Nail Turganov",
         followers=2_000_000, avg_risk=80.0,
         notes="8M+ tenge received for casino advertising. AFM protocol."),
    dict(username="oomariko_", platform="instagram", display_name="Mariam Kulzhabaeva",
         followers=719_000, avg_risk=75.0,
         notes="350K tenge per casino registration story. AFM confirmed."),
    dict(username="baller_shymside", platform="instagram", display_name="Shyngys Kopbaev",
         followers=361_000, avg_risk=70.0,
         notes="Fined 5 times for gambling advertising."),
    dict(username="rinat_shamshyrak", platform="instagram", display_name="Rinat Shamshyrak",
         followers=600_000, avg_risk=68.0,
         notes="Admin proceedings for gambling ads."),
    dict(username="zhanabylov_e", platform="instagram", display_name="Erbolat Zhanabylov",
         followers=8_000_000, avg_risk=72.0,
         notes="Fake lottery scheme: 11 cars, paid course 30K tenge."),
    dict(username="nurgazy_toktarov", platform="tiktok", display_name="Nurgazy Toktarov",
         followers=500_000, avg_risk=78.0,
         notes="15.8M tenge for online casino promotion. AFM data."),
    dict(username="homm9k", platform="tiktok", display_name="HOMA",
         followers=54_100_000, avg_risk=0.0,
         notes="Kazakhstan TikTok #1 - 54M followers, monitor only."),
    dict(username="de.shik", platform="tiktok", display_name="De Shik",
         followers=24_700_000, avg_risk=0.0,
         notes="24.7M TikTok followers, monitor only."),
    dict(username="ten_yujin", platform="tiktok", display_name="Ten Yujin",
         followers=20_800_000, avg_risk=0.0,
         notes="20.8M TikTok, KZ/Korean, monitor only."),
    dict(username="dragon_knm1", platform="tiktok", display_name="Dragon Nurgel",
         followers=7_300_000, avg_risk=0.0,
         notes="7.3M TikTok gaming/humor, monitor only."),
    dict(username="aidaserikova25", platform="instagram", display_name="Aida Serikova",
         followers=4_000_000, avg_risk=0.0,
         notes="4M Instagram lifestyle, monitor only."),
    dict(username="ddanastan_", platform="tiktok", display_name="Dana Stan",
         followers=5_600_000, avg_risk=0.0,
         notes="5.6M TikTok, monitor only."),
]

# Known fraud Telegram bots / channels seen in collected casino content.
BOT_ENTITIES = [
    dict(value="@mbkz_bot", risk=80.0, notes="Mostbet KZ support bot"),
    dict(value="@Loto_Play", risk=75.0, notes="Mentioned in top_casino_kz posts"),
    dict(value="@kentovkz", risk=70.0, notes="Casino Golden Star admin"),
]


def _ensure_columns(db) -> None:
    """Idempotently add the watchlist columns (the app does not auto-migrate)."""
    from sqlalchemy import text

    for stmt in (
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS status VARCHAR DEFAULT 'active'",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS account_type VARCHAR DEFAULT ''",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS notes TEXT DEFAULT ''",
    ):
        db.execute(text(stmt))
    db.commit()


def main() -> None:
    sys.path.insert(0, "/app")
    from app.database import SessionLocal
    from app.models import Account, Entity

    db = SessionLocal()
    seeded = 0
    ent_seeded = 0
    try:
        _ensure_columns(db)

        for inf in INFLUENCERS:
            acc_id = f"acc_{inf['platform']}_{inf['username']}"[:120]
            acc = (
                db.query(Account)
                .filter(Account.username == inf["username"], Account.platform == inf["platform"])
                .first()
            ) or db.get(Account, acc_id)
            if acc is None:
                acc = Account(id=acc_id, username=inf["username"], platform=inf["platform"])
                db.add(acc)
            acc.display_name = inf["display_name"]
            acc.followers = inf["followers"]
            acc.avg_risk = inf["avg_risk"]
            acc.status = "watchlist"
            acc.account_type = "influencer"
            acc.notes = inf["notes"]
            acc.verified = True
            if not (acc.bio or ""):
                acc.bio = inf["notes"]
            seeded += 1

        for b in BOT_ENTITIES:
            existing = (
                db.query(Entity)
                .filter(Entity.type == "telegram", Entity.value == b["value"])
                .first()
            )
            if existing is None:
                ent_id = f"ent_telegram_{abs(hash(b['value'])) % 10_000_000}"
                if db.get(Entity, ent_id) is None:
                    db.add(Entity(id=ent_id, type="telegram", value=b["value"],
                                  risk=b["risk"], notes=b["notes"]))
                    ent_seeded += 1
            else:
                existing.notes = b["notes"]
                existing.risk = max(existing.risk or 0.0, b["risk"])

        db.commit()

        watch = db.query(Account).filter(Account.status == "watchlist").all()
        high = [a for a in watch if (a.avg_risk or 0) > 60]
        reach = sum(int(a.followers or 0) for a in watch)
        print("=" * 52)
        print(f"  Influencers seeded/updated:     {seeded}")
        print(f"  Total watchlist accounts in DB: {len(watch)}")
        print(f"  High-risk (avg_risk > 60):      {len(high)}")
        print(f"  Total follower reach covered:   {reach:,}")
        print(f"  Fraud bot entities seeded:      {ent_seeded}")
        print("=" * 52)
    finally:
        db.close()


if __name__ == "__main__":
    main()

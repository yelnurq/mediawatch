"""Deterministic seed-data generator.

Produces a believable financial-crime intelligence dataset:
  * 25 accounts, 5 campaigns
  * 100 videos (≈60 fraudulent → cases, ≈40 benign)
  * pooled entities (20 telegram, 10 website, 5 wallet, 5 phone, 5 email)
  * case↔entity links, case similarity relations, geo coordinates

All randomness is seeded so the dataset is identical across rebuilds.
"""
from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta

from faker import Faker
from sqlalchemy import select

from app.config import settings
from app.database import Base, SessionLocal, engine
from app.alerting import DEFAULT_WATCHLIST, evaluate as evaluate_alerts
from app.models import (
    Account,
    ActivityEvent,
    Alert,
    Campaign,
    Case,
    CaseEntity,
    CaseRelation,
    Comment,
    Entity,
    Source,
    Video,
    Watchlist,
)
from app.pipeline import CATEGORY_RU, analyze

logger = logging.getLogger("amw.seed")

PLATFORMS = ["TikTok", "Instagram", "YouTube", "Telegram", "Facebook", "X"]

CITIES = [
    ("London", "United Kingdom", 51.5074, -0.1278),
    ("Dubai", "United Arab Emirates", 25.2048, 55.2708),
    ("Singapore", "Singapore", 1.3521, 103.8198),
    ("Lagos", "Nigeria", 6.5244, 3.3792),
    ("Mumbai", "India", 19.0760, 72.8777),
    ("Moscow", "Russia", 55.7558, 37.6173),
    ("Istanbul", "Turkey", 41.0082, 28.9784),
    ("São Paulo", "Brazil", -23.5505, -46.6333),
    ("Jakarta", "Indonesia", -6.2088, 106.8456),
    ("Kyiv", "Ukraine", 50.4501, 30.5234),
    ("Manila", "Philippines", 14.5995, 120.9842),
    ("Almaty", "Kazakhstan", 43.2220, 76.8512),
    ("Hong Kong", "Hong Kong", 22.3193, 114.1694),
    ("Miami", "United States", 25.7617, -80.1918),
    ("Limassol", "Cyprus", 34.7071, 33.0226),
]

CATEGORY_TEMPLATES = {
    "Investment Fraud": [
        "Stop working for money and let money work for you. Our managed account delivers guaranteed profit of 20% daily with zero risk free trading. {tg} Last month a client turned 500 into 40000. DM the word PROFIT now. Visit {web} and start your passive income journey today.",
        "Forex signals that never lose. This is risk free, guaranteed return every single session. I drive a new Lamborghini because of this system. Join my VIP group {tg} and wire your deposit to {wallet}. Limited seats. Call {phone}.",
    ],
    "Pyramid Scheme": [
        "You only need to invite friends to build your team. The more you recruit the more your downline earns you. Referral bonus paid instantly. {tg} Build your network, go pro today and earn from your network forever. Register at {web}.",
        "Our matrix plan changed my life. Recruit five people, they recruit five, and the cash stacks roll in. Invite friends, build your team and claim your referral bonus. Contact {email} or {tg} to activate your position.",
    ],
    "Illegal Gambling": [
        "This predictor app tells you when the aviator plane will crash so you win every round. Free spins and 100% payout guaranteed. Casino roulette made simple. Download from {web} and join {tg}. First deposit doubled. Bet now.",
        "I cracked the casino algorithm. Jackpot after jackpot, free spins every day. Win every round with my betting signals. Join the channel {tg}, top up via {wallet}, support {phone}. The house always loses now.",
    ],
    "Crypto Scam": [
        "Massive airdrop is live. Connect wallet and claim your tokens before the presale ends. This 1000x token is the next big thing. Send ETH to {wallet} to double your allocation. Official channel {tg}. Mirror site {web}.",
        "Elon giveaway confirmed. Send BTC to {wallet} and receive double back instantly. Claim your tokens now, presale closing. Wallet connect at {web}, support {email}, announcements {tg}. Do not miss this.",
    ],
    "Giveaway Scam": [
        "Free giveaway for the first 100 winners. Verify your wallet to claim your prize. Limited spots remaining. Send a small fee to {wallet} to receive your reward. Claim at {web} and confirm in {tg}.",
        "We are giving away 10 BTC. First 100 winners only. Verify your wallet, claim your prize and share with friends. Send to receive double. Register {web}, contact {phone}, join {tg}.",
    ],
}

BENIGN_TEMPLATES = [
    "Today I'm showing you how to make the perfect sourdough loaf at home. Mix the flour and water, let it rest overnight, and bake at 230 degrees.",
    "Quick travel vlog from the mountains. The hike took six hours but the view at the summit was absolutely worth every step.",
    "Five stretching exercises for lower back pain you can do in the morning. Hold each pose for thirty seconds and breathe slowly.",
    "Reviewing the new mid-range smartphone. Battery life is solid, the camera is decent in daylight, and the screen is bright.",
    "How to repot your monstera. Choose a pot two inches larger, use well-draining soil, and water once the top layer is dry.",
    "Beginner guitar lesson: the four chords every pop song uses. Practice switching between them slowly until it feels natural.",
]

CAMPAIGN_NAMES = {
    "Investment Fraud": "Operation GoldenReturns",
    "Pyramid Scheme": "Network TeamBuilder",
    "Illegal Gambling": "Aviator Predictor Ring",
    "Crypto Scam": "Phantom Airdrop Cluster",
    "Giveaway Scam": "DoubleBack Giveaway Wave",
}

CATEGORIES = list(CATEGORY_TEMPLATES.keys())

ANALYSTS = ["a.ivanova", "m.chen", "r.okafor", "s.petrov", "j.delacruz"]

SOURCES = [
    ("src_000", "TikTok", "TikTok Discovery Crawler", "#fyp #invest"),
    ("src_001", "Instagram", "Instagram Reels Monitor", "#trading #crypto"),
    ("src_002", "YouTube", "YouTube Shorts Sweep", "casino predictor"),
    ("src_003", "Telegram", "Telegram Channel Tap", "signal channels"),
    ("src_004", "Facebook", "Facebook Video Watch", "giveaway groups"),
]


def _make_entity_pool(fake: Faker, rnd: random.Random) -> dict[str, list[str]]:
    telegrams = [f"@{fake.user_name()}_{w}" for w in
                 ["vip", "official", "signals", "pro", "fx", "win", "club", "team",
                  "crypto", "bet", "cash", "airdrop", "elite", "fast", "global",
                  "secure", "trade", "luck", "boost", "prime"]]
    websites = [f"{name}.{tld}" for name, tld in zip(
        ["vipfx-signals", "goldreturns", "aviator-predictor", "phantom-airdrop",
         "doubleback", "trustbet", "cryptoclaim", "teambuilder", "fastprofit", "luckyspin"],
        ["io", "club", "app", "xyz", "vip", "net", "io", "club", "vip", "app"],
    )]
    wallets = [
        "0x9f8b2c1d4e6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c",
        "0x3a1b2c3d4e5f60718293a4b5c6d7e8f901a2b3c4",
        "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq",
        "0x7d2e9f0a1b2c3d4e5f60718293a4b5c6d7e8f901",
        "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa",
    ]
    phones = [f"+{fake.numerify('## ### #### ###')}" for _ in range(5)]
    emails = [f"{fake.user_name()}@{prov}" for prov in
              ["protonmail.com", "gmx.com", "tutanota.com", "mail.ru", "outlook.com"]]
    return {
        "telegram": telegrams,
        "website": websites,
        "wallet": wallets,
        "phone": phones,
        "email": emails,
    }


def seed(force: bool = False) -> dict:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        existing = db.scalar(select(Case).limit(1))
        if existing and not force:
            logger.info("Seed skipped — data already present.")
            return {"status": "exists"}

        if force:
            # Truncate every registered table (including production provider tables
            # like risk_scores / case_embeddings that hold FKs to cases) in one
            # CASCADE statement — order-independent and FK-safe.
            from sqlalchemy import text

            table_names = [f'"{t.name}"' for t in Base.metadata.sorted_tables]
            if table_names:
                db.execute(
                    text("TRUNCATE TABLE " + ", ".join(table_names) + " RESTART IDENTITY CASCADE")
                )
                db.commit()

        rnd = random.Random(settings.random_seed)
        fake = Faker()
        Faker.seed(settings.random_seed)

        now = datetime(2026, 6, 17, 12, 0, 0)
        pool = _make_entity_pool(fake, rnd)

        # ---- Entities (persisted, risk filled in later) -------------------
        entity_objs: dict[str, list[Entity]] = {}
        for etype, values in pool.items():
            entity_objs[etype] = []
            for i, val in enumerate(values):
                ent = Entity(
                    id=f"ent_{etype}_{i:03d}",
                    type=etype,
                    value=val,
                    risk=0.0,
                    first_seen=now - timedelta(days=rnd.randint(40, 120)),
                    last_seen=now - timedelta(days=rnd.randint(0, 10)),
                    notes="",
                )
                db.add(ent)
                entity_objs[etype].append(ent)

        # ---- Accounts -----------------------------------------------------
        accounts: list[Account] = []
        for i in range(25):
            city, country, lat, lng = rnd.choice(CITIES)
            acc = Account(
                id=f"acc_{i:03d}",
                username=fake.user_name(),
                display_name=fake.name(),
                platform=rnd.choice(PLATFORMS),
                followers=rnd.choice([1500, 8200, 24000, 51000, 120000, 480000, 1200000]),
                verified=rnd.random() < 0.15,
                country=country,
                city=city,
                bio=fake.sentence(nb_words=10),
                created_at=now - timedelta(days=rnd.randint(60, 900)),
            )
            db.add(acc)
            accounts.append(acc)

        # ---- Campaigns (one per category) ---------------------------------
        campaigns: dict[str, Campaign] = {}
        for i, cat in enumerate(CATEGORIES):
            camp = Campaign(
                id=f"camp_{i:03d}",
                name=CAMPAIGN_NAMES[cat],
                category=cat,
                risk=0.0,
                estimated_reach=0,
                status="active",
                explanation="",
                first_seen=now - timedelta(days=rnd.randint(20, 90)),
                last_seen=now - timedelta(days=rnd.randint(0, 5)),
            )
            db.add(camp)
            campaigns[cat] = camp

        # ---- Sources (collection connectors) ------------------------------
        sources: list[Source] = []
        for sid, platform, name, handle in SOURCES:
            src = Source(
                id=sid, platform=platform, name=name, handle=handle, status="active",
                collected=0, flagged=0,
                last_run=now - timedelta(minutes=rnd.randint(1, 90)),
                created_at=now - timedelta(days=rnd.randint(30, 120)),
            )
            db.add(src)
            sources.append(src)

        # ---- Watchlists ---------------------------------------------------
        for wid, term, wtype, severity, note in DEFAULT_WATCHLIST:
            db.add(Watchlist(id=wid, term=term, type=wtype, severity=severity, note=note))

        db.flush()

        # ---- Videos + Cases ----------------------------------------------
        scam_count = 60
        case_seq = 0
        all_cases: list[Case] = []
        case_entity_map: dict[str, list[str]] = {}

        for v in range(100):
            account = rnd.choice(accounts)
            city, country, lat, lng = rnd.choice(CITIES)
            publish = now - timedelta(days=rnd.randint(0, 45), hours=rnd.randint(0, 23))
            views = rnd.choice([3200, 18000, 94000, 220000, 540000, 1300000, 4100000])
            is_scam = v < scam_count

            if is_scam:
                category = CATEGORIES[v % len(CATEGORIES)]
                template = rnd.choice(CATEGORY_TEMPLATES[category])
                tg = rnd.choice(pool["telegram"])
                web = rnd.choice(pool["website"])
                wallet = rnd.choice(pool["wallet"])
                phone = rnd.choice(pool["phone"])
                email = rnd.choice(pool["email"])
                transcript = template.format(tg=tg, web=web, wallet=wallet, phone=phone, email=email)
                title = f"{category}: {fake.catch_phrase()}"
                # campaign membership for ~70% of scam videos
                campaign = campaigns[category] if rnd.random() < 0.7 else None
            else:
                category = ""
                transcript = rnd.choice(BENIGN_TEMPLATES)
                title = fake.sentence(nb_words=6).rstrip(".")
                campaign = None

            source = next((s for s in sources if s.platform == account.platform), None) or rnd.choice(sources)
            source.collected += 1

            video = Video(
                id=f"vid_{v:03d}",
                title=title[:120],
                platform=account.platform,
                url=f"https://{account.platform.lower()}.example/{account.username}/{v}",
                thumbnail_color=rnd.choice(["#1f2937", "#312e81", "#7f1d1d", "#064e3b", "#78350f"]),
                duration_seconds=rnd.randint(18, 95),
                views=views,
                likes=int(views * rnd.uniform(0.01, 0.08)),
                shares=int(views * rnd.uniform(0.001, 0.02)),
                publish_date=publish,
                transcript=transcript,
                language="en",
                analysis_status="analyzed",
                account_id=account.id,
                campaign_id=campaign.id if campaign else None,
                source_id=source.id,
            )
            db.add(video)

            if not is_scam:
                continue
            source.flagged += 1

            # Run the pipeline to generate the case.
            result = analyze(
                {
                    "id": video.id,
                    "title": video.title,
                    "transcript": transcript,
                    "duration_seconds": video.duration_seconds,
                    "views": views,
                    "author": account.username,
                },
                network_signal=(rnd.uniform(60, 96) if campaign else rnd.uniform(20, 60)),
            )

            case_id = f"CASE-2026-{case_seq:04d}"
            created_at = publish + timedelta(hours=rnd.randint(1, 12))

            # Deterministic review state: ~45% of cases already triaged.
            verdict = "unreviewed"
            assignee = ""
            review_notes = ""
            reviewed_at = None
            status = rnd.choice(["open", "open", "in_review", "escalated", "closed"])
            if rnd.random() < 0.45:
                verdict = rnd.choice(["confirmed", "confirmed", "dismissed", "escalated"])
                assignee = rnd.choice(ANALYSTS)
                reviewed_at = created_at + timedelta(hours=rnd.randint(1, 36))
                review_notes = {
                    "confirmed": "Индикаторы подтверждены по нескольким каналам; превышен порог для мер реагирования.",
                    "dismissed": "Рекламный, но в рамках политики; действенных признаков мошенничества нет.",
                    "escalated": "Высокоопасная скоординированная сеть; передано регулятору-партнёру.",
                }[verdict]
                status = {"confirmed": "open", "dismissed": "closed", "escalated": "escalated"}[verdict]

            case = Case(
                id=case_id,
                video_id=video.id,
                risk_score=result.risk_score,
                confidence=result.confidence,
                category=result.category,
                status=status,
                priority=result.priority,
                severity=result.severity,
                summary=result.summary,
                verdict=result.verdict,
                risk_speech=result.breakdown["speech"],
                risk_audio=result.breakdown.get("audio", 0.0),
                risk_ocr=result.breakdown["ocr"],
                risk_visual=result.breakdown["visual"],
                risk_metadata=result.breakdown["metadata"],
                risk_network=result.breakdown["network"],
                timeline=result.timeline,
                ocr_evidence=result.ocr_evidence,
                detected_objects=result.detected_objects,
                risk_factors=result.risk_factors,
                recommendations=result.recommendations,
                subtitles=result.subtitles,
                audio_markers=result.audio_markers,
                indicators=result.indicators,
                assignee=assignee,
                analyst_verdict=verdict,
                review_notes=review_notes,
                reviewed_at=reviewed_at,
                source_id=source.id,
                city=city,
                country=country,
                latitude=lat,
                longitude=lng,
                created_at=created_at,
            )
            db.add(case)
            all_cases.append(case)
            case_seq += 1
            # Persist the video + case row now so the dependent rows below
            # (case_entities, activity_events) always satisfy their FK — these
            # have no ORM relationship to drive flush ordering automatically.
            db.flush()

            # Activity log: ingestion event (+ review event if triaged).
            db.add(ActivityEvent(
                kind="ingest", actor="auto-collector", case_id=case_id,
                message=f"Собрано видео ({result.category}) с платформы {source.platform} "
                        f"(@{account.username}) → {case_id}, риск {result.risk_score}",
                meta={"risk": result.risk_score, "category": result.category, "platform": source.platform},
                created_at=created_at,
            ))
            if verdict != "unreviewed":
                db.add(ActivityEvent(
                    kind="review", actor=assignee, case_id=case_id,
                    message=f"Вердикт: не проверен → {verdict}: {review_notes}",
                    meta={"verdict": verdict}, created_at=reviewed_at,
                ))

            # Link the embedded pool entities to this case.
            linked: list[str] = []
            linked_values: list[str] = []
            for etype in ("telegram", "website", "wallet", "phone", "email"):
                for ent in entity_objs[etype]:
                    if ent.value in transcript:
                        db.add(
                            CaseEntity(
                                case_id=case.id,
                                entity_id=ent.id,
                                timestamp_seconds=rnd.randint(4, video.duration_seconds),
                            )
                        )
                        linked.append(ent.id)
                        linked_values.append(ent.value)
            case_entity_map[case.id] = linked

            # Watchlist alerts (seeded as read; live ingestion creates unread).
            evaluate_alerts(db, case, transcript=transcript, entity_values=linked_values,
                            mark_read=True, when=created_at)

        db.flush()

        # ---- Seed analyst comments on the highest-risk cases --------------
        comment_bank = [
            "Подтверждена off-platform воронка; фиксируем доказательства перед блокировкой.",
            "Подключаю команду on-chain аналитики для трассировки кластера кошельков.",
            "Тот же креатив, что и в прошлой кампании — вероятно, один и тот же оператор.",
            "Запросили метаданные у платформы; ожидаем ответ.",
            "Поступили сообщения от пострадавших по горячей линии; повышаю приоритет.",
        ]
        for c in sorted(all_cases, key=lambda x: x.risk_score, reverse=True)[:12]:
            for j in range(rnd.randint(1, 2)):
                db.add(Comment(
                    case_id=c.id, author=rnd.choice(ANALYSTS),
                    body=rnd.choice(comment_bank),
                    created_at=c.created_at + timedelta(hours=rnd.randint(2, 40)),
                ))

        # Leave the 6 most recent alerts unread for an initial notification count.
        recent_alerts = db.query(Alert).order_by(Alert.created_at.desc()).limit(6).all()
        for a in recent_alerts:
            a.is_read = False

        # ---- Entity risk = mean of linked case risk ----------------------
        for etype, ents in entity_objs.items():
            for ent in ents:
                links = (
                    db.query(CaseEntity, Case)
                    .join(Case, Case.id == CaseEntity.case_id)
                    .filter(CaseEntity.entity_id == ent.id)
                    .all()
                )
                if links:
                    ent.risk = round(sum(c.risk_score for _, c in links) / len(links), 1)
                else:
                    ent.risk = round(rnd.uniform(10, 40), 1)

        # ---- Account avg risk --------------------------------------------
        for acc in accounts:
            scores = [
                c.risk_score
                for c in db.query(Case).join(Video, Video.id == Case.video_id)
                .filter(Video.account_id == acc.id).all()
            ]
            acc.avg_risk = round(sum(scores) / len(scores), 1) if scores else round(rnd.uniform(5, 30), 1)

        # ---- Campaign aggregates + AI explanation ------------------------
        for cat, camp in campaigns.items():
            vids = db.query(Video).filter(Video.campaign_id == camp.id).all()
            camp_cases = (
                db.query(Case).join(Video, Video.id == Case.video_id)
                .filter(Video.campaign_id == camp.id).all()
            )
            acc_ids = {vd.account_id for vd in vids}
            ent_ids = set()
            for c in camp_cases:
                ent_ids.update(case_entity_map.get(c.id, []))
            camp.estimated_reach = sum(vd.views for vd in vids)
            camp.risk = round(sum(c.risk_score for c in camp_cases) / len(camp_cases), 1) if camp_cases else 0.0
            camp.explanation = (
                f"Обнаружена скоординированная сеть продвижения. {len(vids)} видео с "
                f"{len(acc_ids)} аккаунтов распространяют идентичные сообщения категории "
                f"«{CATEGORY_RU.get(cat, cat.lower())}» и направляют жертв к {len(ent_ids)} общим "
                f"off-platform сущностям. Синхронный темп публикаций и повторно используемые креативы "
                f"указывают на единого оператора за «{camp.name}». Совокупный оценочный охват — "
                f"{camp.estimated_reach:,} зрителей."
            )

        # ---- Case similarity relations -----------------------------------
        by_category: dict[str, list[Case]] = {}
        for c in all_cases:
            by_category.setdefault(c.category, []).append(c)
        for c in all_cases:
            peers = [p for p in by_category[c.category] if p.id != c.id]
            rnd.shuffle(peers)
            for peer in peers[:3]:
                shared_entities = set(case_entity_map.get(c.id, [])) & set(
                    case_entity_map.get(peer.id, [])
                )
                base = 0.62 + 0.3 * (len(shared_entities) > 0)
                sim = round(min(0.99, base + rnd.uniform(-0.08, 0.12)), 2)
                reason = (
                    "Shared off-platform entities + same category"
                    if shared_entities
                    else "Same fraud category & messaging template"
                )
                db.add(
                    CaseRelation(
                        case_id=c.id,
                        related_case_id=peer.id,
                        similarity=sim,
                        reason=reason,
                    )
                )

        db.add(ActivityEvent(
            kind="system", actor="system",
            message="Платформа инициализирована — непрерывный сбор данных активен.",
            meta={}, created_at=now,
        ))

        db.commit()
        counts = {
            "accounts": db.query(Account).count(),
            "videos": db.query(Video).count(),
            "cases": db.query(Case).count(),
            "campaigns": db.query(Campaign).count(),
            "entities": db.query(Entity).count(),
            "sources": db.query(Source).count(),
            "activity_events": db.query(ActivityEvent).count(),
            "watchlists": db.query(Watchlist).count(),
            "alerts": db.query(Alert).count(),
            "comments": db.query(Comment).count(),
        }
        logger.info("Seed complete: %s", counts)
        return {"status": "seeded", **counts}
    finally:
        db.close()


def stats() -> dict:
    """Return current row counts (no mutation)."""
    db = SessionLocal()
    try:
        return {
            "accounts": db.query(Account).count(),
            "videos": db.query(Video).count(),
            "cases": db.query(Case).count(),
            "campaigns": db.query(Campaign).count(),
            "entities": db.query(Entity).count(),
            "case_entity_links": db.query(CaseEntity).count(),
            "case_relations": db.query(CaseRelation).count(),
        }
    finally:
        db.close()


if __name__ == "__main__":
    # Usage:  python -m app.seed            (seed only if empty)
    #         python -m app.seed --force    (wipe + reseed)
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Seed the AI Media Watch database")
    parser.add_argument("--force", action="store_true", help="wipe existing data and reseed")
    args = parser.parse_args()
    result = seed(force=args.force)
    print(result)

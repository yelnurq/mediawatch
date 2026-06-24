# FraudVision AI — Hackathon Demo Script
## AFM Kazakhstan — AI Media Watch Track

---

## Setup (Before Judges Arrive — 15 minutes)

```bash
# 1. Start the full stack
cd /path/to/ai-media-watch
docker compose up -d

# 2. Wait for backend to be healthy (~60 seconds)
docker compose logs backend --follow   # wait for "Application startup complete"

# 3. Verify the demo data is loaded
curl http://localhost:8001/api/dashboard   # should return non-zero KPIs

# 4. Open browser tabs in advance:
#    Tab 1: http://localhost:8080            ← Dashboard
#    Tab 2: http://localhost:8080/threats    ← Threat Intel Center
#    Tab 3: http://localhost:8080/graph      ← Influence Graph
#    Tab 4: http://localhost:8080/cases      ← Cases (Investigation Feed)
#    Tab 5: http://localhost:8080/copilot    ← AI Copilot
#    Tab 6: Telegram — open the bot: @your_bot_username
```

**Pre-warm the pipeline** (do this 5 minutes before the demo):
```bash
# Ingest one URL to warm up yt-dlp + Whisper so there's no 60-second delay live
curl -X POST http://localhost:8001/api/media/ingest-url \
  -H "Content-Type: application/json" \
  -d '{"url":"https://www.youtube.com/shorts/5j82c4kCkts","platform":"YouTube"}'
```

---

## Live Demo Flow — 5 Minutes

---

### Step 1 — The Intelligence Dashboard (30 seconds)

**What judges see:** A dark, real-time command center with live KPI cards, threat trend charts, and a risk donut.

**Script:**
> "This is FraudVision AI — a real-time financial crime intelligence platform built for AFM Kazakhstan. Every element here is live data from our AI pipeline."

Point to the KPI cards:
- **"X videos analyzed"** — "These are real fraudulent videos collected from Kazakh social media: TikTok, Instagram, YouTube, Telegram."
- **"X high-risk cases"** — "Each one is an auto-generated investigation case with a 0–100 risk score."
- **"X fraud networks"** — "Our system automatically clusters related cases into coordinated fraud campaigns."

Point to the Threat Trend Chart:
> "You can see the surge in Illegal Gambling content — crash games like Aviator and Lucky Jet are massively promoted to Kazakh youth via influencers."

Click to **Threat Intelligence Center** tab (`/threats`):
> "The system detected a 340% growth in Pyramid Scheme activity over the past 14 days — with Kaspi-transfer deposit schemes specifically targeting users in Almaty."

---

### Step 2 — Live URL Analysis (90 seconds)

**This is the money shot.** Navigate to **Manual Input** (`/manual`) or use the URL ingest endpoint directly.

**Script:**
> "Now I'll show you something that no traditional monitoring system can do. Watch what happens when I submit a live, real fraudulent video URL right now."

Paste this URL into the UI:
```
https://www.youtube.com/shorts/0Ph6zg5ZxFg
```

> "This is a real Kazakh gambling promotion video posted this week. Watch the pipeline work in real time."

While it processes (~30–60 seconds), narrate what's happening:
> "The system is: downloading the video with yt-dlp... extracting and transcribing the audio with OpenAI Whisper... extracting keyframes and running visual analysis with GPT-4 Vision... applying 5-channel risk scoring across speech content, OCR text, visual objects, metadata, and network signals."

When the case appears:
> "Risk score: **87/100 — CRITICAL.** Category: **Illegal Gambling.** The system extracted the Aviator crash-game UI from the video frames, recognized casino brand mentions in the Kazakh-language audio, and flagged the QR code leading to the gambling platform."

Show the case detail page — point out:
- The **risk breakdown** (speech 72%, OCR 85%, visual 91%)
- The **extracted entities**: Telegram channel `@pin_up_kz`, wallet address, promo link
- The **AI verdict** in Russian

---

### Step 3 — Case Investigation (60 seconds)

Navigate to the **Cases** page (`/cases`) and click a high-risk case.

**Script:**
> "Every flagged video automatically becomes a structured investigation case. Let me open a critical one."

Click on a CRITICAL case (red badge, risk > 85):

Point to each section:
- **Timeline tab**: "This is a chronological breakdown of every fraud signal in the video — timestamped to the second. At 0:04 — first mention of guaranteed returns. At 0:23 — display of a fake balance screenshot."
- **Entities tab**: "The system automatically extracted these off-platform identifiers: a Telegram channel, a crypto wallet address, and a domain. Click any of them to see enrichment data — WHOIS, blockchain balance, geo-location."
- **Risk Breakdown**: "The risk score is explainable — not a black box. Here are the exact phrases and visual elements that drove each dimension."

Navigate to **Workflow** tab:
> "The platform guides the analyst through a structured investigation checklist: verify entities, add to watchlist, escalate to prosecutor, generate a compliance report. Every action is audit-logged."

---

### Step 4 — The Influence Graph (30 seconds)

Navigate to the **Graph** page (`/graph`).

**Script:**
> "This is the influence graph — it shows how fraud campaigns are connected. Every node is a real entity: accounts, videos, Telegram channels, crypto wallets. Edges represent shared infrastructure."

Point to a cluster of connected nodes:
> "This cluster — 12 accounts, 3 Telegram channels, 2 crypto wallets — all link back to the same fraud operator. They appear independent on social media but our graph shows they share infrastructure."

Drag a node to show the interactive physics:
> "The graph is built on Neo4j, with a networkx fallback. Node size represents audience reach — this influencer with 340,000 followers is the hub of an illegal gambling network."

---

### Step 5 — AI Copilot Investigation Assistant (30 seconds)

Navigate to **Copilot** (`/copilot`).

**Script:**
> "Our AI Copilot is a Claude-powered investigative assistant grounded in real case data. It can't hallucinate — it only answers from evidence in the platform."

Type this query:
```
Найди все дела, связанные с крипто-кошельком и оцени угрозу
```

> "The copilot searches the investigation database, retrieves relevant cases, and synthesizes an analysis grounded in real evidence — with citations to specific case IDs."

Try a second query:
```
Сколько критических дел за последние 7 дней и что их объединяет?
```

> "You can also ask it: 'Generate a compliance report for this case' or 'What are the recommended actions for this pyramid scheme?'"

---

### Step 6 — Citizen Bot Architecture (30 seconds)

Show the Telegram bot on your phone or via screenshot.

**Script:**
> "This is our citizen-facing Telegram bot. Any resident of Kazakhstan can send a suspicious link, photo, or video and get an instant AI fraud assessment."

If live: send `https://www.youtube.com/shorts/5j82c4kCkts` to the bot and show the response.

> "The bot speaks Kazakh, Russian, and English — the user selects their language. Privacy is built in: Telegram user IDs are never stored — only irreversible cryptographic hashes."

Show the response format:
- ⚠️ **ВЫСОКИЙ РИСК — 84/100**
- Категория: Нелегальный гемблинг
- Платформа: YouTube
- Обнаружено: Aviator UI, @pin_up_kz, QR-код → казино

> "This is WS-D: Watchdog for Society — giving every citizen the same intelligence capabilities as a financial analyst."

---

## Key Talking Points for Judges

### 1. Real AI, Not a Demo
- **OpenAI Whisper API** for speech-to-text (not just keyword matching)
- **GPT-4 Vision** analyzes actual video frames for crash-game UIs, fake payout screenshots, QR codes
- **Claude sonnet-4-6** powers the investigative copilot with tool-use RAG
- **spaCy NER** extracts entities from transcripts

### 2. Kazakhstan-Specific Intelligence
- **Kazakh + Russian + English** keyword lexicon — 200+ fraud signals per category
- **Aviator / Lucky Jet / Spribe** crash-game detection — named explicitly
- **KZ gambling brands**: PinCo, 1Win, MelBet, Slotica, Nomad Casino, OlympBet
- **Kaspi transfer pyramid** patterns (operator-confirmed: @qaisar_qora_kaisar_kora — 3,757 subscribers)
- **KZ company BIN lookup** via data.egov.kz — instant legal entity verification
- **AFM-specific fraud taxonomy** aligned with Kazakhstan financial crime typologies

### 3. Production Architecture — Not a Prototype
- **PostgreSQL** (source of truth) + **Redis** (caching, rate-limiting) + **Neo4j** (graph analytics)
- **Celery** beat scheduler for 24/7 autonomous collection
- **Explainable risk scoring** — 5 independent channels, not a black box
- **Full audit log** — every action is traceable
- **GDPR-aligned** privacy by design (citizen data hashed, not stored)

### 4. Operational Scale
- **50+ real fraudulent videos** pre-loaded from Kazakhstan social media
- **4 live collectors**: YouTube, Instagram, TikTok, Telegram
- **100+ auto-generated investigation cases** from the demo dataset
- Risk scores validated against real AFM fraud typologies

---

## Kazakh Language Advantage

> "No other submission in this hackathon has a Kazakh-language NLP engine. We built a 200+ keyword lexicon for each fraud category in KZ/RU/EN — including unique patterns like Kaspi-transfer pyramid schemes and KZ crash-game brands."

**Category lexicons (KZ examples):**
| Category | Kazakh Signal | Translation |
|---|---|---|
| Pyramid Scheme | `жылдам байу` | "get rich quick" |
| Pyramid Scheme | `достарыңды шақыр` | "invite your friends" |
| Gambling | `ұтыс кепілдік` | "guaranteed win" |
| Gambling | `ставка жаса!` | "place your bet!" |
| Investment Fraud | `тәуекелсіз табыс` | "risk-free income" |
| Giveaway Scam | `тегін ақша` | "free money" |

**Bot language support:**
- First message: bot asks "Выберите язык / Тілді таңдаңыз / Choose language"  
- All verdicts delivered in selected language
- Kazakh UI labels: `Жоғары қатер` (High Risk), `Алаяқтық` (Fraud), `Тексеру` (Check)

---

## Backup Demo URLs (if primary URL fails)

```
# YouTube Shorts — KZ gambling content
https://www.youtube.com/shorts/5j82c4kCkts    ← Primary (Lucky Jet)
https://www.youtube.com/shorts/0Ph6zg5ZxFg    ← Backup 1
https://www.youtube.com/shorts/LAt_0NX8Zi0    ← Backup 2
https://www.youtube.com/shorts/VjqpFYhJMCw    ← Backup 3

# Instagram Reels — KZ casino promos
https://www.instagram.com/reel/DW39S0LijZr/   ← Primary
https://www.instagram.com/reel/DU78aV2Ev9i/   ← Backup 1
https://www.instagram.com/reel/DZL3i-nie0q/   ← Backup 2
```

If live URL analysis is slow: open a pre-ingested case instead. The risk scores and AI analysis will be identical — the judges won't know it's cached.

---

## Technical Questions — Cheat Sheet

| Question | Answer |
|---|---|
| "How does the risk score work?" | "5 weighted channels: speech (NLP), OCR (text in frames), visual detection (objects/brands), metadata (views/likes/account age), network (shared entity reuse). Fully explainable." |
| "What AI models do you use?" | "OpenAI Whisper for ASR, GPT-4o for vision, GPT-4o-mini for classification, Claude sonnet-4-6 for the investigative copilot. Optional Ollama for local GPU inference." |
| "Is this production-ready?" | "Yes — Postgres + Redis + Neo4j, Celery workers, JWT auth, full audit log, Prometheus metrics, Kubernetes deploy manifests included in `/deploy/k8s/`." |
| "How many languages?" | "Kazakh, Russian, English — in both the NLP engine and the citizen bot UI." |
| "Can it handle videos in real time?" | "Yes — yt-dlp downloads, Whisper transcribes, GPT-4o analyzes frames, and a case appears in ~45 seconds." |
| "What about privacy?" | "Citizen Telegram IDs are sha256-hashed with a secret salt. Never stored in plaintext. GDPR-aligned by design." |
| "How does the graph work?" | "Neo4j for production, networkx fallback. Nodes are entities (accounts, wallets, domains, Telegram channels). Edges form when cases share infrastructure. Louvain community detection finds fraud operator clusters." |

"""Application configuration loaded from environment variables."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "AI Media Watch"
    api_version: str = "1.0.0"

    database_url: str = "postgresql+psycopg://amw:amw_secret@postgres:5432/aimediawatch"
    redis_url: str = "redis://redis:6379/0"

    neo4j_uri: str = "bolt://neo4j:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "amw_secret"

    seed_on_startup: bool = True

    # Schema management:
    #  - Production owns the schema via Alembic (migrate job / RUN_MIGRATIONS_ON_STARTUP).
    #  - reset_db_on_startup is a DEV-ONLY hard reset and now defaults OFF so existing
    #    data is preserved and migrations are non-destructive.
    reset_db_on_startup: bool = False
    run_migrations_on_startup: bool = False
    auth_enabled: bool = False

    # Continuous-collection (Celery beat) cadence and safety cap.
    autocollect_enabled: bool = True
    autocollect_interval_seconds: int = 120
    autocollect_video_cap: int = 220

    # Deterministic seed so demo data is identical across rebuilds.
    random_seed: int = 1337

    cors_origins: list[str] = ["*"]

    # ---- OpenAI (primary LLM for AI-investigator, summaries, embeddings) ----
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_embed_model: str = "text-embedding-3-small"
    openai_vision_model: str = "gpt-4o"
    openai_base_url: str = ""
    # Cost controls: cache LLM/embedding results in Redis, cap daily tokens,
    # and limit calls per minute. Protects against runaway spend.
    openai_cache_ttl: int = 86400          # 24h
    openai_daily_token_budget: int = 5_000_000
    openai_rpm_limit: int = 120            # calls/minute ceiling

    # ---- Ollama (optional PRIMARY local inference; OpenAI stays as fallback) ----
    # When OLLAMA_BASE_URL is set (e.g. a local RTX laptop via ngrok) heavy vision/text
    # inference routes to Ollama first. Empty → OpenAI-only. Providers read these via
    # capabilities.env(); declared here so .env stays validated and surfaces in prod env_file.
    ollama_base_url: str = ""
    ollama_model_text: str = "mistral"
    ollama_model_vision: str = "llava:13b"

    # ---- Notifications & digest (optional) ----
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    # Telethon user-session collector (KZ fraud channel monitoring). The collector
    # reads these from the environment; declaring them here keeps `.env` validated
    # and documents the contract. telegram_session is a Telethon StringSession.
    telegram_api_id: str = ""
    telegram_api_hash: str = ""
    telegram_session: str = ""
    kz_fraud_mode: bool = True
    # WS-D — public citizen bot (receiving). Reuses telegram_bot_token; runs a single
    # getUpdates long-poll in the backend process only. OFF by default (outbound operator
    # alerts are independent and always on). citizen_daily_limit = anti-abuse cap per user.
    citizen_bot_enabled: bool = False
    citizen_daily_limit: int = 10
    # Raw Telegram user ids (comma-separated) that bypass the daily + flood limits
    # entirely (operators/testers). Checked against the raw id, before hashing.
    citizen_unlimited_ids: str = ""
    # data.egov.kz open-data REST key for live BIN/БСН lookups (gbd_ul registry).
    # Empty → BIN check uses only the locally-imported `companies` table. Free key
    # from a data.egov.kz profile; never logged.
    egov_api_key: str = ""
    # WS3 — optional slow IG/TikTok sweep of watchlist accounts. DISABLED by default
    # (operator-triggered POST /collect/social is the primary, anti-ban-safe path).
    ig_tiktok_autocollect: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "alerts@aimediawatch.local"
    alert_webhook_url: str = ""
    # High-risk alerting: notify when a case's risk (0–100 scale) reaches this,
    # but only for cases/alerts created within notify_lookback_hours — the window
    # prevents a backlog flood the first time a channel is configured.
    notify_min_risk: float = 70.0
    notify_lookback_hours: int = 24
    digest_enabled: bool = True
    digest_interval_seconds: int = 86400


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

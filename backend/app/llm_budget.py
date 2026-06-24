"""Контроль затрат на OpenAI: кэш ответов (Redis), дневной лимит токенов,
ограничение вызовов в минуту и метрики. Всё graceful — при недоступности Redis
кэш/лимиты просто пропускаются, не ломая вызовы."""
from __future__ import annotations

import hashlib
import logging
import time

from app.config import settings

logger = logging.getLogger("amw.llm_budget")

_redis = None
_redis_tried = False
_metrics = None


def _r():
    global _redis, _redis_tried
    if _redis is None and not _redis_tried:
        _redis_tried = True
        try:
            import redis  # lazy

            _redis = redis.from_url(settings.redis_url, socket_connect_timeout=2,
                                    socket_timeout=2, decode_responses=True)
            _redis.ping()
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM cache/budget Redis unavailable: %s", exc)
            _redis = None
    return _redis


def _today() -> str:
    # time.gmtime avoids the workflow-only Date restrictions (this is app code).
    return time.strftime("%Y%m%d", time.gmtime())


def key_for(kind: str, *parts: str) -> str:
    h = hashlib.sha256(("|".join([kind, *[str(p) for p in parts]])).encode()).hexdigest()
    return f"llm:cache:{kind}:{h}"


def cache_get(key: str) -> str | None:
    r = _r()
    if not r:
        return None
    try:
        return r.get(key)
    except Exception:  # noqa: BLE001
        return None


def cache_set(key: str, value: str) -> None:
    r = _r()
    if not r or value is None:
        return
    try:
        r.setex(key, settings.openai_cache_ttl, value)
    except Exception:  # noqa: BLE001
        pass


def budget_ok() -> bool:
    """True если сегодняшний расход токенов ниже лимита (или Redis недоступен)."""
    r = _r()
    if not r:
        return True
    try:
        used = int(r.get(f"llm:tokens:{_today()}") or 0)
        return used < settings.openai_daily_token_budget
    except Exception:  # noqa: BLE001
        return True


def budget_add(tokens: int) -> None:
    r = _r()
    if not r or not tokens:
        return
    try:
        k = f"llm:tokens:{_today()}"
        r.incrby(k, int(tokens))
        r.expire(k, 172800)
    except Exception:  # noqa: BLE001
        pass


def rpm_ok() -> bool:
    r = _r()
    if not r:
        return True
    try:
        k = f"llm:rpm:{int(time.time() // 60)}"
        n = r.incr(k)
        r.expire(k, 120)
        return n <= settings.openai_rpm_limit
    except Exception:  # noqa: BLE001
        return True


def tokens_today() -> int:
    r = _r()
    if not r:
        return 0
    try:
        return int(r.get(f"llm:tokens:{_today()}") or 0)
    except Exception:  # noqa: BLE001
        return 0


def _m():
    global _metrics
    if _metrics is None:
        try:
            from prometheus_client import Counter, Histogram

            _metrics = {
                "calls": Counter("amw_openai_calls_total", "OpenAI calls", ["op", "result"]),
                "tokens": Counter("amw_openai_tokens_total", "OpenAI tokens", ["op"]),
                "latency": Histogram("amw_openai_latency_seconds", "OpenAI latency", ["op"]),
            }
        except Exception:  # noqa: BLE001
            _metrics = {}
    return _metrics


def record(op: str, result: str, tokens: int = 0, latency: float = 0.0) -> None:
    m = _m()
    if not m:
        return
    try:
        m["calls"].labels(op=op, result=result).inc()
        if tokens:
            m["tokens"].labels(op=op).inc(tokens)
        if latency:
            m["latency"].labels(op=op).observe(latency)
    except Exception:  # noqa: BLE001
        pass

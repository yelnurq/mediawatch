"""Observability: Prometheus metrics, OpenTelemetry tracing and Sentry.

This module is *additive* and *defensive*: every heavy/optional dependency is
imported lazily inside functions and wrapped in ``try/except ImportError`` so the
lean base image always boots. The Prometheus client is a light base dependency,
but it too is imported lazily and guarded so that even a stripped image cannot
crash on ``instrument(app)``.

Public surface:

* ``instrument(app)`` — mount ``/metrics``, wire OpenTelemetry (when
  ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set) and Sentry (when ``SENTRY_DSN`` is set).
* ``track(stage)`` — context manager that times an AI stage and records it on
  ``ai_stage_latency_seconds`` (and ``ocr_latency_seconds`` for the ``ocr`` stage).
* ``observe_ingestion(seconds)`` — record an end-to-end ingestion latency sample.
* ``set_queue_depth(value, queue="celery")`` — set the Celery queue-depth gauge.
* ``record_collector_failure(collector="unknown")`` — increment the failure counter.

All metric objects are created once, lazily, and cached. If ``prometheus_client``
is somehow absent the helpers degrade to no-ops and ``track`` still times the block
(so callers may log/inspect ``elapsed``) without raising.
"""
from __future__ import annotations

import contextlib
import logging
import threading
import time
from typing import Iterator, Optional

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.observability")

# Valid AI stage labels for ai_stage_latency_seconds.
_STAGES = ("asr", "ocr", "detection", "ner", "risk")

_lock = threading.Lock()
_metrics: dict = {}
_metrics_ready = False
_otel_ready = False
_sentry_ready = False


# --------------------------------------------------------------------------- #
# Metric registry (lazy, cached)
# --------------------------------------------------------------------------- #
def _ensure_metrics() -> Optional[dict]:
    """Create (once) and return the Prometheus metric objects, or None.

    Returns ``None`` when ``prometheus_client`` is not installed — callers then
    treat metric operations as no-ops.
    """
    global _metrics_ready
    if _metrics_ready:
        return _metrics or None

    with _lock:
        if _metrics_ready:
            return _metrics or None
        _metrics_ready = True

        if not has_module("prometheus_client"):
            record("observability.metrics", "disabled", "prometheus_client not installed")
            return None

        try:
            from prometheus_client import Counter, Gauge, Histogram
        except ImportError as exc:  # pragma: no cover - defensive
            record("observability.metrics", "disabled", f"import failed: {exc}")
            return None

        # Latency buckets tuned for media-processing stages (seconds).
        _buckets = (
            0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0,
            30.0, 60.0, 120.0, 300.0, 600.0,
        )

        ingestion_latency = Histogram(
            "ingestion_latency_seconds",
            "End-to-end media ingestion latency in seconds.",
            buckets=_buckets,
        )
        ai_stage_latency = Histogram(
            "ai_stage_latency_seconds",
            "Per-stage AI processing latency in seconds.",
            ("stage",),
            buckets=_buckets,
        )
        ocr_latency = Histogram(
            "ocr_latency_seconds",
            "OCR processing latency in seconds.",
            buckets=_buckets,
        )
        queue_depth = Gauge(
            "celery_queue_depth",
            "Number of pending tasks in a Celery queue.",
            ("queue",),
        )
        collector_failures = Counter(
            "collector_failures_total",
            "Total number of collector failures.",
            ("collector",),
        )

        _metrics.update(
            ingestion_latency=ingestion_latency,
            ai_stage_latency=ai_stage_latency,
            ocr_latency=ocr_latency,
            queue_depth=queue_depth,
            collector_failures=collector_failures,
        )
        record("observability.metrics", "real", "prometheus_client metrics registered")
        return _metrics


# --------------------------------------------------------------------------- #
# Public metric helpers
# --------------------------------------------------------------------------- #
@contextlib.contextmanager
def track(stage: str) -> Iterator[dict]:
    """Time an AI ``stage`` and record it on the latency histograms.

    Usage::

        with track("ocr"):
            run_ocr(...)

    Yields a small mutable dict whose ``elapsed`` key is populated on exit, so
    callers may read the measured duration even when Prometheus is unavailable.
    The timing always runs; metric recording is best-effort.
    """
    label = stage if stage in _STAGES else "other"
    state: dict = {"stage": label, "elapsed": 0.0}
    start = time.perf_counter()
    try:
        yield state
    finally:
        elapsed = time.perf_counter() - start
        state["elapsed"] = elapsed
        metrics = _ensure_metrics()
        if metrics:
            try:
                metrics["ai_stage_latency"].labels(stage=label).observe(elapsed)
                if label == "ocr":
                    metrics["ocr_latency"].observe(elapsed)
            except Exception:  # pragma: no cover - never let metrics break callers
                logger.debug("failed to record ai_stage_latency for %s", label, exc_info=True)


def observe_ingestion(seconds: float) -> None:
    """Record an end-to-end ingestion latency sample (best-effort)."""
    metrics = _ensure_metrics()
    if not metrics:
        return
    try:
        metrics["ingestion_latency"].observe(max(0.0, float(seconds)))
    except Exception:  # pragma: no cover
        logger.debug("failed to observe ingestion latency", exc_info=True)


@contextlib.contextmanager
def track_ingestion() -> Iterator[dict]:
    """Context manager timing end-to-end ingestion onto ingestion_latency_seconds."""
    state: dict = {"elapsed": 0.0}
    start = time.perf_counter()
    try:
        yield state
    finally:
        elapsed = time.perf_counter() - start
        state["elapsed"] = elapsed
        observe_ingestion(elapsed)


def set_queue_depth(value: float, queue: str = "celery") -> None:
    """Set the Celery queue-depth gauge for ``queue`` (best-effort)."""
    metrics = _ensure_metrics()
    if not metrics:
        return
    try:
        metrics["queue_depth"].labels(queue=queue).set(float(value))
    except Exception:  # pragma: no cover
        logger.debug("failed to set queue depth", exc_info=True)


def record_collector_failure(collector: str = "unknown") -> None:
    """Increment the collector failure counter for ``collector`` (best-effort)."""
    metrics = _ensure_metrics()
    if not metrics:
        return
    try:
        metrics["collector_failures"].labels(collector=collector).inc()
    except Exception:  # pragma: no cover
        logger.debug("failed to record collector failure", exc_info=True)


# --------------------------------------------------------------------------- #
# OpenTelemetry / Sentry wiring
# --------------------------------------------------------------------------- #
def _init_sentry() -> None:
    global _sentry_ready
    if _sentry_ready:
        return
    dsn = env("SENTRY_DSN")
    if not dsn:
        record("observability.sentry", "disabled", "SENTRY_DSN not set")
        return
    if not has_module("sentry_sdk"):
        record("observability.sentry", "fallback", "sentry-sdk not installed")
        return
    try:
        import sentry_sdk

        traces_rate = 0.0
        try:
            traces_rate = float(env("SENTRY_TRACES_SAMPLE_RATE", "0") or "0")
        except ValueError:
            traces_rate = 0.0
        sentry_sdk.init(
            dsn=dsn,
            environment=env("SENTRY_ENVIRONMENT", "production"),
            release=env("SENTRY_RELEASE") or None,
            traces_sample_rate=traces_rate,
        )
        _sentry_ready = True
        record("observability.sentry", "real", "sentry initialized")
    except Exception as exc:  # pragma: no cover - defensive
        record("observability.sentry", "fallback", f"init failed: {exc}")


def _init_otel(app) -> None:
    global _otel_ready
    if _otel_ready:
        return
    endpoint = env("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        record("observability.otel", "disabled", "OTEL_EXPORTER_OTLP_ENDPOINT not set")
        return
    if not has_module(
        "opentelemetry",
        "opentelemetry.sdk",
        "opentelemetry.instrumentation.fastapi",
    ):
        record("observability.otel", "fallback", "opentelemetry packages not installed")
        return
    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        service_name = env("OTEL_SERVICE_NAME", "ai-media-watch")

        # Set a global TracerProvider only once.
        provider = trace.get_tracer_provider()
        if not isinstance(provider, TracerProvider):
            provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
            trace.set_tracer_provider(provider)

        try:
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
                OTLPSpanExporter,
            )

            exporter = OTLPSpanExporter(endpoint=endpoint, insecure=True)
        except ImportError:
            # Fall back to HTTP exporter packaging if gRPC variant is unavailable.
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # type: ignore
                OTLPSpanExporter,
            )

            exporter = OTLPSpanExporter(endpoint=endpoint)

        provider.add_span_processor(BatchSpanProcessor(exporter))

        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app)

        # SQLAlchemy instrumentation is optional; wire it when present.
        if has_module("opentelemetry.instrumentation.sqlalchemy"):
            try:
                from opentelemetry.instrumentation.sqlalchemy import (
                    SQLAlchemyInstrumentor,
                )

                from app.database import engine

                SQLAlchemyInstrumentor().instrument(engine=engine)
            except Exception:  # pragma: no cover - SA instrumentation is best-effort
                logger.debug("SQLAlchemy OTel instrumentation skipped", exc_info=True)

        _otel_ready = True
        record("observability.otel", "real", f"otel exporting to {endpoint}")
    except Exception as exc:  # pragma: no cover - defensive
        record("observability.otel", "fallback", f"otel init failed: {exc}")


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def instrument(app) -> None:
    """Wire observability onto a FastAPI ``app``. Never raises.

    * Mounts a ``/metrics`` endpoint exposing the Prometheus registry.
    * Initializes Sentry when ``SENTRY_DSN`` is set.
    * Wires OpenTelemetry when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set.
    """
    try:
        _init_sentry()
    except Exception:  # pragma: no cover
        logger.warning("sentry init failed", exc_info=True)

    try:
        _init_otel(app)
    except Exception:  # pragma: no cover
        logger.warning("otel init failed", exc_info=True)

    # Ensure metrics exist (no-op when prometheus_client is absent).
    _ensure_metrics()

    try:
        from starlette.responses import Response

        @app.get("/metrics", include_in_schema=False)
        def metrics() -> "Response":  # noqa: D401
            if not has_module("prometheus_client"):
                return Response(
                    content="# prometheus_client not installed\n",
                    media_type="text/plain; charset=utf-8",
                )
            from prometheus_client import (
                CONTENT_TYPE_LATEST,
                REGISTRY,
                generate_latest,
            )

            # Refresh queue depth opportunistically from Celery if available.
            try:
                _refresh_queue_depth()
            except Exception:  # pragma: no cover
                pass

            return Response(
                content=generate_latest(REGISTRY),
                media_type=CONTENT_TYPE_LATEST,
            )
    except Exception:  # pragma: no cover - defensive
        logger.warning("failed to mount /metrics endpoint", exc_info=True)


def _refresh_queue_depth() -> None:
    """Best-effort sampling of Celery queue depth from the broker.

    Uses the Redis broker length when the broker is Redis; silently no-ops on
    any other broker or when Celery/Redis are unavailable.
    """
    if not has_module("prometheus_client"):
        return
    try:
        from app.celery_app import celery_app  # type: ignore

        broker_url = getattr(celery_app.conf, "broker_url", "") or ""
    except Exception:
        return
    if not broker_url.startswith("redis"):
        return
    if not has_module("redis"):
        return
    try:
        import redis

        client = redis.Redis.from_url(broker_url)
        depth = client.llen("celery")
        set_queue_depth(depth, queue="celery")
    except Exception:  # pragma: no cover
        return

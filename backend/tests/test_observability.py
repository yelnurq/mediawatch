"""Tests for the observability module.

These pass WITHOUT the optional OTel/Sentry deps installed. They assert that:

* ``instrument(app)`` mounts ``/metrics`` and it renders on a dummy FastAPI app.
* ``track`` times AI stages and (when prometheus_client is present) records them.
* OTel/Sentry stay disabled when their env vars are unset, and never raise.
* The helpers degrade to no-ops without raising.
"""
from __future__ import annotations

import importlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import observability


@pytest.fixture
def app():
    return FastAPI()


def test_metrics_endpoint_renders(app):
    observability.instrument(app)
    client = TestClient(app)
    resp = client.get("/metrics")
    assert resp.status_code == 200
    # Prometheus is a base dep, so real metrics should render.
    body = resp.text
    assert "ai_stage_latency_seconds" in body or "prometheus_client not installed" in body


def test_track_times_stage_and_records():
    # Generate a sample, then assert the metric count increased.
    with observability.track("ocr") as state:
        pass
    assert state["elapsed"] >= 0.0

    metrics = observability._ensure_metrics()
    if metrics is None:
        pytest.skip("prometheus_client not installed")

    # ocr stage must feed both ai_stage_latency and ocr_latency.
    from prometheus_client import generate_latest, REGISTRY

    dump = generate_latest(REGISTRY).decode()
    assert 'ai_stage_latency_seconds_count{stage="ocr"}' in dump
    assert "ocr_latency_seconds_count" in dump


def test_unknown_stage_labeled_other():
    with observability.track("totally-unknown") as state:
        assert state["stage"] == "other"


def test_helpers_never_raise():
    # These must be safe to call regardless of optional deps.
    observability.observe_ingestion(1.23)
    observability.set_queue_depth(5, queue="celery")
    observability.record_collector_failure("youtube")
    with observability.track_ingestion() as st:
        pass
    assert st["elapsed"] >= 0.0


def test_otel_disabled_without_env(app, monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    observability._otel_ready = False
    observability._init_otel(app)
    assert observability._otel_ready is False


def test_sentry_disabled_without_env(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    observability._sentry_ready = False
    observability._init_sentry()
    assert observability._sentry_ready is False


def test_metrics_disabled_without_prometheus(monkeypatch):
    # Force the "no prometheus_client" branch and assert graceful no-op.
    monkeypatch.setattr(observability, "_metrics_ready", False)
    monkeypatch.setattr(observability, "_metrics", {})
    monkeypatch.setattr(observability, "has_module", lambda *names: False)
    assert observability._ensure_metrics() is None
    # Helpers must still not raise when metrics are disabled.
    observability.observe_ingestion(0.1)
    observability.set_queue_depth(1)
    observability.record_collector_failure("x")


def test_track_real_branch_when_prometheus_present(monkeypatch):
    if not observability.has_module("prometheus_client"):
        pytest.skip("prometheus_client not installed")
    metrics = observability._ensure_metrics()
    assert metrics is not None
    assert "ingestion_latency" in metrics
    assert "collector_failures" in metrics

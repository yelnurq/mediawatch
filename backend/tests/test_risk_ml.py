"""Tests for the hybrid (rule + ML) risk engine.

These pass WITHOUT the optional GPU/ML deps and exercise:
  * feature_vector layout & stability (pure-python hashing vectorizer, lexical,
    metadata, pure-python graph centrality, risk signals).
  * predict() heuristic fallback returning a score within [0, 100].
  * hybrid_score() blending behaviour and clamping.
  * train() on a tiny synthetic frame (skipped only if neither lightgbm nor
    sklearn is installed) -> predict() returns a value within [0, 100].
  * graceful train() behaviour with insufficient / single-class data.

The training tests monkeypatch the DB frame builder so no real database is
required.
"""
from __future__ import annotations

import os
import tempfile

import pytest

from app.ml import risk_model


# ---------------------------------------------------------------------------
# Feature vector
# ---------------------------------------------------------------------------
def test_feature_vector_layout_stable():
    fv = risk_model.feature_vector({})
    assert fv["names"] == risk_model.FEATURE_NAMES
    assert len(fv["vector"]) == len(risk_model.FEATURE_NAMES)
    assert all(isinstance(x, float) for x in fv["vector"])
    # All-empty context -> all zeros.
    assert all(x == 0.0 for x in fv["vector"])


def test_feature_vector_nlp_normalised():
    fv = risk_model.feature_vector({"transcript": "invest now invest now crypto crypto"})
    nlp = [fv["named"][n] for n in risk_model.FEATURE_NAMES if n.startswith("nlp_h")]
    norm = sum(v * v for v in nlp) ** 0.5
    # Either zero (degenerate) or unit-normalised.
    assert abs(norm - 1.0) < 1e-6 or norm == 0.0


def test_feature_vector_lexical_and_meta():
    ctx = {
        "transcript": "URGENT!! invest now, guaranteed profit, send to wallet https://t.me/scam",
        "views": 100000,
        "likes": 5000,
        "shares": 1000,
        "duration_seconds": 60,
        "followers": 200,
        "account_age_days": 3,
    }
    fv = risk_model.feature_vector(ctx)
    named = fv["named"]
    assert named["lex_urgency_terms"] > 0
    assert named["lex_money_terms"] > 0
    assert named["lex_url_count"] >= 1
    assert named["meta_views_log"] > 0
    assert named["meta_account_age_days"] == 3.0
    # engagement ratio = (likes+shares)/views = 6000/100000
    assert abs(named["meta_engagement_ratio"] - 0.06) < 1e-6


def test_graph_features_pure_python():
    # Two cases sharing entity e1; c1 also has e2. Pure-python path is used when
    # networkx is absent; when present, nx gives equivalent ordering.
    ctx = {
        "case_id": "c1",
        "graph": {
            "case_id": "c1",
            "edges": [("c1", "e1"), ("c1", "e2"), ("c2", "e1"), ("c3", "e2")],
        },
    }
    fv = risk_model.feature_vector(ctx)
    named = fv["named"]
    assert named["graph_degree"] == 2.0  # c1 touches e1, e2
    # c1 co-occurs with c2 (via e1) and c3 (via e2) -> 2 shared-entity cases.
    assert named["graph_shared_entity_cases"] == 2.0
    assert 0.0 <= named["graph_pagerank"] <= 1.0
    assert 0.0 <= named["graph_degree_centrality"] <= 1.0


def test_repeated_identifier_features_passthrough():
    ctx = {"repeated_wallets": 3, "repeated_phones": 2, "watchlist_matches": 4}
    named = risk_model.feature_vector(ctx)["named"]
    assert named["risk_repeated_wallets"] == 3.0
    assert named["risk_repeated_phones"] == 2.0
    assert named["risk_watchlist_matches"] == 4.0


# ---------------------------------------------------------------------------
# predict() — heuristic fallback (no model on disk)
# ---------------------------------------------------------------------------
def test_predict_heuristic_in_range(monkeypatch, tmp_path):
    # Point MODEL_DIR at an empty temp dir so no model is found -> fallback.
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    risk_model._LOADED = None  # reset cache
    out = risk_model.predict({
        "transcript": "guaranteed profit invest now",
        "rule_score": 70,
        "watchlist_matches": 2,
        "repeated_wallets": 1,
    })
    assert out["mode"] == "fallback"
    assert out["backend"] == "heuristic"
    assert 0.0 <= out["ml_score"] <= 100.0
    assert isinstance(out["contributing_factors"], list)


def test_predict_heuristic_zero_context(monkeypatch, tmp_path):
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    risk_model._LOADED = None
    out = risk_model.predict({})
    assert 0.0 <= out["ml_score"] <= 100.0


# ---------------------------------------------------------------------------
# hybrid_score()
# ---------------------------------------------------------------------------
def test_hybrid_score_blend_and_bounds():
    assert risk_model.hybrid_score(0, 0) == 0.0
    assert risk_model.hybrid_score(100, 100) == 100.0
    # default weight 0.5 -> midpoint
    assert risk_model.hybrid_score(40, 80, ml_weight=0.5) == 60.0
    # weight 0 -> pure rule
    assert risk_model.hybrid_score(30, 90, ml_weight=0.0) == 30.0
    # weight 1 -> pure ml
    assert risk_model.hybrid_score(30, 90, ml_weight=1.0) == 90.0
    # clamps out-of-range inputs
    assert risk_model.hybrid_score(200, -50) <= 100.0
    assert risk_model.hybrid_score(200, -50) >= 0.0
    # tolerant of bad types
    assert 0.0 <= risk_model.hybrid_score("x", None) <= 100.0


def test_hybrid_score_env_weight(monkeypatch):
    monkeypatch.setenv("RISK_ML_WEIGHT", "0.25")
    # 0.75*40 + 0.25*80 = 30 + 20 = 50
    assert risk_model.hybrid_score(40, 80) == 50.0


# ---------------------------------------------------------------------------
# train() on a tiny synthetic frame -> predict in [0,100]
# ---------------------------------------------------------------------------
def _synthetic_frame():
    """Two well-separated classes over the real feature layout."""
    names = list(risk_model.FEATURE_NAMES)
    rule_idx = names.index("risk_rule_score")
    wl_idx = names.index("risk_watchlist_matches")
    urg_idx = names.index("lex_urgency_terms")
    X, y = [], []
    for i in range(20):
        # high-risk class
        hi = [0.0] * len(names)
        hi[rule_idx] = 80.0 + (i % 5)
        hi[wl_idx] = 3.0
        hi[urg_idx] = 4.0
        X.append(hi)
        y.append(1)
        # low-risk class
        lo = [0.0] * len(names)
        lo[rule_idx] = 10.0 + (i % 5)
        lo[wl_idx] = 0.0
        lo[urg_idx] = 0.0
        X.append(lo)
        y.append(0)
    return X, y, names


@pytest.mark.skipif(
    not (risk_model.has_module("lightgbm") or risk_model.has_module("sklearn"))
    or not risk_model.has_module("joblib"),
    reason="requires joblib and lightgbm/sklearn",
)
def test_train_synthetic_then_predict(monkeypatch, tmp_path):
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    risk_model._LOADED = None

    X, y, names = _synthetic_frame()
    monkeypatch.setattr(risk_model, "build_frame", lambda db: (X, y, names))

    metrics = risk_model.train(db=None)
    assert metrics["status"] == "trained"
    assert metrics["backend"] in ("lightgbm", "sklearn-gbc")
    assert os.path.exists(risk_model.model_path())

    # Reload and predict on a high-risk-looking context.
    risk_model._LOADED = None
    out = risk_model.predict({
        "transcript": "urgent guaranteed profit invest now",
        "rule_score": 85,
        "watchlist_matches": 3,
    })
    assert out["mode"] == "real"
    assert 0.0 <= out["ml_score"] <= 100.0
    # The high-risk sample should generally outscore a clean one.
    clean = risk_model.predict({"transcript": "cooking tutorial", "rule_score": 5})
    assert 0.0 <= clean["ml_score"] <= 100.0


def test_train_insufficient_data(monkeypatch, tmp_path):
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    if not risk_model.has_module("joblib"):
        pytest.skip("joblib required for this branch")
    names = list(risk_model.FEATURE_NAMES)
    monkeypatch.setattr(
        risk_model, "build_frame", lambda db: ([[0.0] * len(names)] * 3, [0, 1, 0], names)
    )
    res = risk_model.train(db=None)
    assert res["status"] in ("insufficient_data", "disabled")
    assert res["mode"] == "fallback"


def test_train_single_class(monkeypatch, tmp_path):
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    if not (risk_model.has_module("lightgbm") or risk_model.has_module("sklearn")):
        pytest.skip("requires a classifier backend")
    if not risk_model.has_module("joblib"):
        pytest.skip("joblib required")
    names = list(risk_model.FEATURE_NAMES)
    X = [[0.0] * len(names) for _ in range(12)]
    y = [0] * 12  # single class
    monkeypatch.setattr(risk_model, "build_frame", lambda db: (X, y, names))
    res = risk_model.train(db=None)
    assert res["status"] == "single_class"
    assert res["mode"] == "fallback"


def test_train_disabled_without_libs(monkeypatch, tmp_path):
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(risk_model, "has_module", lambda *names: False)
    res = risk_model.train(db=None)
    assert res["status"] == "disabled"
    assert res["mode"] == "fallback"


# ---------------------------------------------------------------------------
# mode() + model_info()
# ---------------------------------------------------------------------------
def test_mode_values(monkeypatch):
    monkeypatch.setattr(risk_model, "has_module", lambda *names: False)
    assert risk_model.mode() == "fallback"

    def _has(*names):
        return all(n in ("sklearn", "joblib") for n in names)

    monkeypatch.setattr(risk_model, "has_module", _has)
    assert risk_model.mode() == "real"


def test_model_info_no_model(monkeypatch, tmp_path):
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    risk_model._LOADED = None
    info = risk_model.model_info()
    assert info["status"] in ("no_model", "loaded")
    assert "libraries" in info
    assert info["feature_count"] == len(risk_model.FEATURE_NAMES)


# ---------------------------------------------------------------------------
# Router smoke (graceful 404 / disabled), in-memory SQLite
# ---------------------------------------------------------------------------
def test_router_score_not_found(monkeypatch, tmp_path):
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base, get_db
    import app.models  # noqa: F401 - register tables
    import app.models_ml  # noqa: F401 - register risk_scores
    from app.routers import risk as risk_router

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    def _override():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(risk_router.router, prefix="/api")
    app.dependency_overrides[get_db] = _override
    client = TestClient(app)

    # Unknown case -> 404 graceful payload, never 500.
    resp = client.post("/api/risk/score/does-not-exist")
    assert resp.status_code == 404
    assert resp.json()["status"] == "not_found"

    # model-info always 200.
    info = client.get("/api/risk/model-info")
    assert info.status_code == 200
    assert "status" in info.json()


def test_router_score_real_case(monkeypatch, tmp_path):
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    risk_model._LOADED = None
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base, get_db
    import app.models  # noqa: F401
    import app.models_ml  # noqa: F401
    from app.models import Account, Case, Video
    from app.routers import risk as risk_router

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    db = Session()
    db.add(Account(id="a1", username="u", display_name="d", platform="tiktok"))
    db.add(Video(id="v1", title="t", platform="tiktok", account_id="a1",
                 transcript="invest now guaranteed profit", views=1000, likes=50))
    db.add(Case(id="c1", video_id="v1", category="scam", risk_score=72.0))
    db.commit()
    db.close()

    def _override():
        d = Session()
        try:
            yield d
        finally:
            d.close()

    app = FastAPI()
    app.include_router(risk_router.router, prefix="/api")
    app.dependency_overrides[get_db] = _override
    client = TestClient(app)

    resp = client.post("/api/risk/score/c1")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert 0.0 <= body["ml_score"] <= 100.0
    assert 0.0 <= body["final_score"] <= 100.0
    assert body["rule_score"] == 72.0
    assert body["persisted"] is True

    # History reflects the persisted row.
    hist = client.get("/api/risk/history/c1")
    assert hist.status_code == 200
    assert len(hist.json()["history"]) == 1

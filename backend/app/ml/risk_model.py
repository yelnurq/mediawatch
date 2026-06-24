"""Hybrid risk model — deterministic rule weights blended with an ML layer.

The platform shipped with a transparent, hand-tuned *rule* risk score
(``Case.risk_score`` and the per-dimension ``risk_speech / risk_ocr / ...``
contributions). This module keeps those rules intact and adds a learned layer:

  * :func:`feature_vector` turns a *case context* dict into a flat, ordered
    numeric feature vector. Features span four families:

      1. NLP   — a fixed-width hashing vectorizer over the transcript (so no
                 vocabulary needs to be persisted), plus simple lexical signals.
      2. Meta  — views, likes, engagement ratios, account age in days.
      3. Graph — degree centrality and PageRank of the case's node over the
                 ``CaseEntity`` bipartite graph (shared entities between cases).
      4. Risk  — watchlist match count, repeated-wallet and repeated-phone
                 counts (re-use of the same identifier across cases).

  * :func:`train` builds a frame from the existing ``cases`` table (label = 1
    when ``analyst_verdict`` is ``confirmed`` or ``escalated`` else 0), trains
    LightGBM when installed otherwise a scikit-learn
    ``GradientBoostingClassifier``, persists the model with joblib to
    ``MODEL_DIR`` (default ``/app/models``) and returns metrics.

  * :func:`predict` loads the persisted model and returns ``ml_score`` in
    ``[0, 100]`` plus the most-contributing features. Without a model (or
    without sklearn/lightgbm) it falls back to a deterministic heuristic so the
    endpoint never 500s.

  * :func:`hybrid_score` blends a rule score and an ML score into a single
    ``[0, 100]`` value.

Every heavy/optional dependency (scikit-learn, lightgbm, networkx, joblib,
scipy) is imported lazily inside functions and wrapped in
``try/except ImportError``; on any missing dependency the function records a
``fallback``/``disabled`` capability and continues / degrades gracefully. The
module never raises at import time and never crashes the app.

Public surface:
    FEATURE_NAMES                       -> ordered list[str] of feature names
    feature_vector(case_ctx)            -> dict(names->float) + list[float]
    train(db)                           -> dict metrics / status
    predict(case_ctx)                   -> dict(ml_score, contributing_factors, mode)
    hybrid_score(rule_score, ml_score)  -> float in [0, 100]
    model_info()                        -> dict describing the persisted model
    mode()                              -> "real" | "fallback" | "disabled"
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import re
from datetime import datetime, timezone

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.ml.risk_model")

_PROVIDER = "risk-ml"
_MODEL_VERSION = "risk_gbm.v1"

# ---------------------------------------------------------------------------
# Feature layout (stable, ordered). Persisted models are tied to this layout
# via the model version; changing the layout means bumping _MODEL_VERSION.
# ---------------------------------------------------------------------------
_NLP_DIM = 32  # hashing-vectorizer buckets over the transcript

_NLP_FEATURES = [f"nlp_h{i}" for i in range(_NLP_DIM)]
_LEX_FEATURES = [
    "lex_len_chars",
    "lex_len_tokens",
    "lex_upper_ratio",
    "lex_digit_ratio",
    "lex_urgency_terms",
    "lex_money_terms",
    "lex_url_count",
]
_META_FEATURES = [
    "meta_views_log",
    "meta_likes_log",
    "meta_shares_log",
    "meta_duration_log",
    "meta_account_age_days",
    "meta_followers_log",
    "meta_engagement_ratio",   # (likes+shares)/views
    "meta_like_view_ratio",
    "meta_share_like_ratio",
    "meta_views_per_follower",
]
_GRAPH_FEATURES = [
    "graph_degree",
    "graph_degree_centrality",
    "graph_pagerank",
    "graph_shared_entity_cases",
]
_RISK_FEATURES = [
    "risk_watchlist_matches",
    "risk_repeated_wallets",
    "risk_repeated_phones",
    "risk_entity_count",
    "risk_rule_score",
]

FEATURE_NAMES: list[str] = (
    _NLP_FEATURES + _LEX_FEATURES + _META_FEATURES + _GRAPH_FEATURES + _RISK_FEATURES
)

# Lexical signal lexicons (language-agnostic-ish, lowercase substring match).
_URGENCY_TERMS = (
    "urgent", "now", "hurry", "limited", "today", "last chance", "act fast",
    "guaranteed", "risk-free", "double your", "100%", "срочно", "гарантия",
)
_MONEY_TERMS = (
    "invest", "profit", "deposit", "withdraw", "wallet", "crypto", "bitcoin",
    "usdt", "btc", "eth", "payout", "bonus", "transfer", "инвест", "прибыль",
)
_URL_RE = re.compile(r"https?://|t\.me/|wa\.me/|@[A-Za-z0-9_]{3,}")
_TOKEN_RE = re.compile(r"[A-Za-zА-Яа-я0-9_]+", re.UNICODE)


# ---------------------------------------------------------------------------
# Mode
# ---------------------------------------------------------------------------
def mode() -> str:
    """``real`` when a gradient-boosting library AND joblib are available
    (training / native prediction possible). ``fallback`` when those are
    missing but we can still produce a deterministic heuristic score.
    ``disabled`` is never returned for prediction (we always have a heuristic);
    it is reserved for training when persistence is impossible.
    """
    if (has_module("lightgbm") or has_module("sklearn")) and has_module("joblib"):
        return "real"
    return "fallback"


def model_dir() -> str:
    return env("MODEL_DIR", "/app/models")


def model_path() -> str:
    return os.path.join(model_dir(), "risk_gbm.joblib")


# ---------------------------------------------------------------------------
# Small numeric helpers
# ---------------------------------------------------------------------------
def _log1p(x) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.0
    if v <= 0:
        return 0.0
    return math.log1p(v)


def _safe_div(a, b) -> float:
    try:
        a = float(a)
        b = float(b)
    except (TypeError, ValueError):
        return 0.0
    if b == 0:
        return 0.0
    return a / b


def _clamp(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))


# ---------------------------------------------------------------------------
# NLP: hashing vectorizer over the transcript (pure-python, no vocabulary)
# ---------------------------------------------------------------------------
def _hashing_vector(text: str, dim: int = _NLP_DIM) -> list[float]:
    """A signed hashing vectorizer (the "hashing trick") implemented in pure
    python so it needs no scikit-learn and no persisted vocabulary. Token
    counts are bucketed by a stable hash; the sign hash reduces collisions.
    The vector is L2-normalised.
    """
    vec = [0.0] * dim
    if not text:
        return vec
    for tok in _TOKEN_RE.findall(text.lower()):
        h = hashlib.md5(tok.encode("utf-8")).digest()  # noqa: S324 - non-crypto use
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if (h[4] & 1) else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def _lexical_features(text: str) -> dict[str, float]:
    text = text or ""
    lower = text.lower()
    tokens = _TOKEN_RE.findall(text)
    n_chars = len(text)
    n_tokens = len(tokens)
    n_upper = sum(1 for c in text if c.isupper())
    n_digit = sum(1 for c in text if c.isdigit())
    urgency = sum(lower.count(t) for t in _URGENCY_TERMS)
    money = sum(lower.count(t) for t in _MONEY_TERMS)
    urls = len(_URL_RE.findall(text))
    return {
        "lex_len_chars": float(n_chars),
        "lex_len_tokens": float(n_tokens),
        "lex_upper_ratio": _safe_div(n_upper, n_chars),
        "lex_digit_ratio": _safe_div(n_digit, n_chars),
        "lex_urgency_terms": float(urgency),
        "lex_money_terms": float(money),
        "lex_url_count": float(urls),
    }


# ---------------------------------------------------------------------------
# Graph centrality over CaseEntity links (networkx, optional)
# ---------------------------------------------------------------------------
def _graph_features(case_ctx: dict) -> dict[str, float]:
    """Degree centrality + PageRank for this case in the case<->entity graph.

    ``case_ctx`` may carry a precomputed ``graph`` payload (built once for a
    batch) or the raw materials to build a tiny local graph:
        case_ctx["graph"] = {
            "case_id": str,
            "edges": [(case_id, entity_id), ...]   # CaseEntity links
        }
    When networkx is unavailable we compute degree centrality and a damped
    power-iteration PageRank in pure python so the feature is always present.
    """
    out = {
        "graph_degree": 0.0,
        "graph_degree_centrality": 0.0,
        "graph_pagerank": 0.0,
        "graph_shared_entity_cases": 0.0,
    }
    g = case_ctx.get("graph") or {}
    edges = g.get("edges") or []
    case_id = g.get("case_id") or case_ctx.get("case_id")
    if not edges or case_id is None:
        return out

    # Build adjacency among CASE nodes that share an entity (entity-projected
    # co-occurrence graph). nodes = case ids.
    entity_to_cases: dict[str, set] = {}
    case_nodes: set = set()
    for c, e in edges:
        case_nodes.add(c)
        entity_to_cases.setdefault(e, set()).add(c)

    # Direct entity degree for this case (how many entities it touches).
    this_case_entities = {e for (c, e) in edges if c == case_id}
    out["graph_degree"] = float(len(this_case_entities))

    # Case co-occurrence adjacency.
    adj: dict[str, set] = {c: set() for c in case_nodes}
    for _e, cases in entity_to_cases.items():
        cases = list(cases)
        for i in range(len(cases)):
            for j in range(i + 1, len(cases)):
                adj[cases[i]].add(cases[j])
                adj[cases[j]].add(cases[i])

    out["graph_shared_entity_cases"] = float(len(adj.get(case_id, set())))
    n = len(case_nodes)
    if n <= 1:
        return out

    if has_module("networkx"):
        try:
            import networkx as nx  # lazy

            G = nx.Graph()
            G.add_nodes_from(case_nodes)
            for c, neigh in adj.items():
                for d in neigh:
                    G.add_edge(c, d)
            dc = nx.degree_centrality(G)
            try:
                pr = nx.pagerank(G, alpha=0.85, max_iter=200)
            except Exception:  # pragma: no cover - convergence edge cases
                pr = {node: 1.0 / n for node in G.nodes()}
            out["graph_degree_centrality"] = float(dc.get(case_id, 0.0))
            out["graph_pagerank"] = float(pr.get(case_id, 0.0))
            return out
        except ImportError:
            record(_PROVIDER, "fallback", "networkx import failed; pure-python graph")
        except Exception as exc:  # pragma: no cover
            logger.warning("networkx graph features failed: %s", exc)

    # Pure-python fallback: degree centrality + power-iteration PageRank.
    out["graph_degree_centrality"] = _safe_div(len(adj.get(case_id, set())), n - 1)
    out["graph_pagerank"] = _pagerank_pure(adj, case_id)
    return out


def _pagerank_pure(adj: dict[str, set], target: str, alpha: float = 0.85,
                   iters: int = 100, tol: float = 1.0e-6) -> float:
    nodes = list(adj.keys())
    n = len(nodes)
    if n == 0 or target not in adj:
        return 0.0
    rank = {node: 1.0 / n for node in nodes}
    for _ in range(iters):
        new = {node: (1.0 - alpha) / n for node in nodes}
        dangling = 0.0
        for node in nodes:
            deg = len(adj[node])
            if deg == 0:
                dangling += rank[node]
                continue
            share = alpha * rank[node] / deg
            for nb in adj[node]:
                new[nb] += share
        # redistribute dangling mass uniformly
        if dangling:
            add = alpha * dangling / n
            for node in nodes:
                new[node] += add
        delta = sum(abs(new[node] - rank[node]) for node in nodes)
        rank = new
        if delta < tol:
            break
    return float(rank.get(target, 0.0))


# ---------------------------------------------------------------------------
# Metadata + risk-signal features
# ---------------------------------------------------------------------------
def _account_age_days(created_at) -> float:
    if not created_at:
        return 0.0
    if isinstance(created_at, str):
        try:
            created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        except ValueError:
            return 0.0
    if not isinstance(created_at, datetime):
        return 0.0
    now = datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return max(0.0, (now - created_at).total_seconds() / 86400.0)


def _meta_features(case_ctx: dict) -> dict[str, float]:
    views = case_ctx.get("views", 0) or 0
    likes = case_ctx.get("likes", 0) or 0
    shares = case_ctx.get("shares", 0) or 0
    duration = case_ctx.get("duration_seconds", 0) or 0
    followers = case_ctx.get("followers", 0) or 0
    age_days = _account_age_days(case_ctx.get("account_created_at"))
    if not age_days and case_ctx.get("account_age_days"):
        age_days = float(case_ctx.get("account_age_days") or 0)
    return {
        "meta_views_log": _log1p(views),
        "meta_likes_log": _log1p(likes),
        "meta_shares_log": _log1p(shares),
        "meta_duration_log": _log1p(duration),
        "meta_account_age_days": float(age_days),
        "meta_followers_log": _log1p(followers),
        "meta_engagement_ratio": _safe_div(likes + shares, views),
        "meta_like_view_ratio": _safe_div(likes, views),
        "meta_share_like_ratio": _safe_div(shares, likes),
        "meta_views_per_follower": _safe_div(views, followers),
    }


def _risk_features(case_ctx: dict) -> dict[str, float]:
    return {
        "risk_watchlist_matches": float(case_ctx.get("watchlist_matches", 0) or 0),
        "risk_repeated_wallets": float(case_ctx.get("repeated_wallets", 0) or 0),
        "risk_repeated_phones": float(case_ctx.get("repeated_phones", 0) or 0),
        "risk_entity_count": float(case_ctx.get("entity_count", 0) or 0),
        "risk_rule_score": float(case_ctx.get("rule_score", 0) or 0),
    }


# ---------------------------------------------------------------------------
# Public: feature_vector
# ---------------------------------------------------------------------------
def feature_vector(case_ctx: dict) -> dict:
    """Compute the full, ordered feature vector for a case context.

    Returns a dict with:
        ``named``  : ordered dict name -> float (len == len(FEATURE_NAMES))
        ``vector`` : list[float] in FEATURE_NAMES order
        ``names``  : FEATURE_NAMES (for convenience / model alignment)
    """
    case_ctx = case_ctx or {}
    transcript = case_ctx.get("transcript", "") or ""

    named: dict[str, float] = {}

    nlp_vec = _hashing_vector(transcript, _NLP_DIM)
    for name, val in zip(_NLP_FEATURES, nlp_vec):
        named[name] = float(val)

    named.update(_lexical_features(transcript))
    named.update(_meta_features(case_ctx))
    named.update(_graph_features(case_ctx))
    named.update(_risk_features(case_ctx))

    # Guarantee every declared feature exists and ordering is stable.
    vector = [float(named.get(name, 0.0)) for name in FEATURE_NAMES]
    ordered = {name: float(named.get(name, 0.0)) for name in FEATURE_NAMES}
    return {"named": ordered, "vector": vector, "names": list(FEATURE_NAMES)}


# ---------------------------------------------------------------------------
# DB frame construction for training
# ---------------------------------------------------------------------------
_POSITIVE_VERDICTS = {"confirmed", "escalated"}


def _ctx_from_case_row(db, case) -> dict:
    """Build a feature context for a persisted Case using the DB.

    Pulls video metadata, account age, entity links (for graph + repeated
    identifier counts) and watchlist matches. All queries are defensive: any
    missing relationship simply yields zeroed features.
    """
    from sqlalchemy import select  # lazy (sqlalchemy is a base dep, but keep local)

    ctx: dict = {
        "case_id": case.id,
        "rule_score": getattr(case, "risk_score", 0.0) or 0.0,
        "transcript": "",
    }

    # Video / account metadata
    try:
        from app.models import Account, Video

        video = db.get(Video, case.video_id) if case.video_id else None
        if video is not None:
            ctx["transcript"] = video.transcript or ""
            ctx["views"] = video.views or 0
            ctx["likes"] = video.likes or 0
            ctx["shares"] = video.shares or 0
            ctx["duration_seconds"] = video.duration_seconds or 0
            acc = db.get(Account, video.account_id) if video.account_id else None
            if acc is not None:
                ctx["followers"] = acc.followers or 0
                ctx["account_created_at"] = acc.created_at
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("video/account ctx failed for %s: %s", case.id, exc)

    # Entity links for this case
    try:
        from app.models import CaseEntity, Entity

        links = db.execute(
            select(CaseEntity.entity_id).where(CaseEntity.case_id == case.id)
        ).scalars().all()
        ctx["entity_count"] = len(links)
        if links:
            ents = db.execute(
                select(Entity).where(Entity.id.in_(links))
            ).scalars().all()
            # Repeated wallet / phone counts: how many of this case's
            # identifiers also appear linked to OTHER cases.
            rep_wallet = rep_phone = 0
            for ent in ents:
                others = db.execute(
                    select(CaseEntity.case_id)
                    .where(CaseEntity.entity_id == ent.id)
                    .where(CaseEntity.case_id != case.id)
                ).scalars().all()
                if others:
                    if ent.type == "wallet":
                        rep_wallet += 1
                    elif ent.type == "phone":
                        rep_phone += 1
            ctx["repeated_wallets"] = rep_wallet
            ctx["repeated_phones"] = rep_phone
    except Exception as exc:  # pragma: no cover
        logger.debug("entity ctx failed for %s: %s", case.id, exc)

    # Graph edges (all CaseEntity links) — bounded for safety.
    try:
        from app.models import CaseEntity

        edges = db.execute(
            select(CaseEntity.case_id, CaseEntity.entity_id).limit(50000)
        ).all()
        ctx["graph"] = {"case_id": case.id, "edges": [(c, e) for c, e in edges]}
    except Exception as exc:  # pragma: no cover
        logger.debug("graph edges failed: %s", exc)

    # Watchlist matches: enabled terms whose value appears in the transcript.
    try:
        from app.models import Watchlist

        wls = db.execute(
            select(Watchlist.term).where(Watchlist.enabled == True)  # noqa: E712
        ).scalars().all()
        text = (ctx.get("transcript") or "").lower()
        ctx["watchlist_matches"] = sum(
            1 for term in wls if term and term.lower() in text
        )
    except Exception as exc:  # pragma: no cover
        logger.debug("watchlist ctx failed: %s", exc)

    return ctx


def build_frame(db):
    """Build (X, y, names) from the existing cases. Returns python lists when
    pandas is unavailable so training never hard-depends on pandas.
    """
    from app.models import Case

    cases = db.query(Case).all()
    rows: list[list[float]] = []
    labels: list[int] = []
    for case in cases:
        ctx = _ctx_from_case_row(db, case)
        fv = feature_vector(ctx)
        rows.append(fv["vector"])
        verdict = (getattr(case, "analyst_verdict", "") or "").lower()
        labels.append(1 if verdict in _POSITIVE_VERDICTS else 0)
    return rows, labels, list(FEATURE_NAMES)


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------
def _new_classifier():
    """Return (estimator, backend_name). LightGBM preferred, else sklearn GBC."""
    if has_module("lightgbm"):
        try:
            import lightgbm as lgb  # lazy

            clf = lgb.LGBMClassifier(
                n_estimators=200,
                learning_rate=0.05,
                num_leaves=31,
                subsample=0.9,
                colsample_bytree=0.9,
                min_child_samples=5,
                random_state=42,
                n_jobs=1,
                verbose=-1,
            )
            return clf, "lightgbm"
        except ImportError:
            pass
    if has_module("sklearn"):
        try:
            from sklearn.ensemble import GradientBoostingClassifier  # lazy

            clf = GradientBoostingClassifier(
                n_estimators=150,
                learning_rate=0.05,
                max_depth=3,
                random_state=42,
            )
            return clf, "sklearn-gbc"
        except ImportError:
            pass
    return None, "none"


def train(db, *, test_size: float = 0.25) -> dict:
    """Train the hybrid ML layer on the existing cases.

    Returns a metrics/status dict. Never raises: on missing libraries or
    insufficient/one-class data it records a graceful capability and returns a
    ``status`` other than ``trained``.
    """
    if not has_module("joblib"):
        record(_PROVIDER, "disabled", "joblib missing; cannot persist model")
        return {
            "status": "disabled",
            "reason": "joblib is not installed; model cannot be persisted",
            "mode": "fallback",
        }

    clf, backend = _new_classifier()
    if clf is None:
        record(_PROVIDER, "fallback", "no lightgbm/sklearn; heuristic only")
        return {
            "status": "disabled",
            "reason": "neither lightgbm nor scikit-learn is installed",
            "mode": "fallback",
        }

    X, y, names = build_frame(db)
    n = len(X)
    if n < 8:
        record(_PROVIDER, "fallback", f"only {n} labelled cases; not training")
        return {
            "status": "insufficient_data",
            "reason": f"need >= 8 labelled cases, have {n}",
            "samples": n,
            "mode": "fallback",
        }
    n_pos = sum(y)
    if n_pos == 0 or n_pos == n:
        record(_PROVIDER, "fallback", "single-class labels; not training")
        return {
            "status": "single_class",
            "reason": "training requires both confirmed/escalated and negative cases",
            "samples": n,
            "positives": n_pos,
            "mode": "fallback",
        }

    metrics = _fit_and_eval(clf, backend, X, y, names, test_size)
    return metrics


def _fit_and_eval(clf, backend, X, y, names, test_size) -> dict:
    import joblib  # lazy

    try:
        from sklearn.metrics import accuracy_score, roc_auc_score
        from sklearn.model_selection import train_test_split
    except ImportError:
        # sklearn metrics unavailable (lightgbm-only env without sklearn is rare
        # but possible) -> train on everything, report training accuracy only.
        clf.fit(X, y)
        preds = clf.predict(X)
        acc = sum(int(p == t) for p, t in zip(preds, y)) / len(y)
        return _persist(clf, backend, names, X, y, {
            "train_accuracy": round(float(acc), 4),
            "auc": None,
            "note": "sklearn metrics unavailable; reported training accuracy",
        })

    stratify = y if (sum(y) > 1 and (len(y) - sum(y)) > 1) else None
    try:
        X_tr, X_te, y_tr, y_te = train_test_split(
            X, y, test_size=test_size, random_state=42, stratify=stratify
        )
    except ValueError:
        X_tr, X_te, y_tr, y_te = X, X, y, y

    clf.fit(X_tr, y_tr)

    acc = float(accuracy_score(y_te, clf.predict(X_te)))
    auc = None
    try:
        if len(set(y_te)) > 1 and hasattr(clf, "predict_proba"):
            proba = [p[1] for p in clf.predict_proba(X_te)]
            auc = float(roc_auc_score(y_te, proba))
    except (ValueError, IndexError):
        auc = None

    return _persist(clf, backend, names, X, y, {
        "test_accuracy": round(acc, 4),
        "auc": round(auc, 4) if auc is not None else None,
        "train_samples": len(X_tr),
        "test_samples": len(X_te),
    })


def _persist(clf, backend, names, X, y, metrics: dict) -> dict:
    import joblib  # lazy

    os.makedirs(model_dir(), exist_ok=True)
    payload = {
        "model": clf,
        "backend": backend,
        "feature_names": list(names),
        "version": _MODEL_VERSION,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "n_samples": len(X),
        "n_positives": int(sum(y)),
    }
    try:
        joblib.dump(payload, model_path())
    except Exception as exc:  # pragma: no cover - disk failure
        record(_PROVIDER, "fallback", f"persist failed: {exc}")
        return {
            "status": "error",
            "reason": f"could not persist model: {exc}",
            "mode": "fallback",
        }

    record(_PROVIDER, "real", f"trained {backend} on {len(X)} cases")
    out = {
        "status": "trained",
        "backend": backend,
        "model_version": _MODEL_VERSION,
        "model_path": model_path(),
        "samples": len(X),
        "positives": int(sum(y)),
        "features": len(names),
        "mode": "real",
    }
    out.update(metrics)
    return out


# ---------------------------------------------------------------------------
# Loading + prediction
# ---------------------------------------------------------------------------
_LOADED = None  # cache: payload dict, or False meaning "tried & unavailable"


def _load_model(force: bool = False):
    global _LOADED
    if _LOADED is not None and not force:
        return _LOADED or None
    if not has_module("joblib"):
        _LOADED = False
        return None
    path = model_path()
    if not os.path.exists(path):
        _LOADED = False
        return None
    try:
        import joblib  # lazy

        payload = joblib.load(path)
        if payload.get("version") != _MODEL_VERSION:
            logger.warning(
                "model version mismatch: %s != %s", payload.get("version"), _MODEL_VERSION
            )
        _LOADED = payload
        return payload
    except Exception as exc:  # pragma: no cover - corrupt model file
        logger.warning("failed to load risk model: %s", exc)
        _LOADED = False
        return None


def _heuristic_score(named: dict[str, float]) -> tuple[float, list[dict]]:
    """Deterministic fallback when no trained model is available. Combines the
    strongest hand-picked signals into a 0-100 score with explanations.
    """
    contributions = [
        ("risk_rule_score", named.get("risk_rule_score", 0.0) * 0.40, "Existing rule score"),
        ("risk_watchlist_matches", min(named.get("risk_watchlist_matches", 0.0) * 8, 25), "Watchlist matches"),
        ("risk_repeated_wallets", min(named.get("risk_repeated_wallets", 0.0) * 10, 20), "Reused crypto wallets"),
        ("risk_repeated_phones", min(named.get("risk_repeated_phones", 0.0) * 8, 16), "Reused phone numbers"),
        ("lex_urgency_terms", min(named.get("lex_urgency_terms", 0.0) * 3, 12), "Urgency language"),
        ("lex_money_terms", min(named.get("lex_money_terms", 0.0) * 2, 12), "Financial-solicitation language"),
        ("graph_pagerank", min(named.get("graph_pagerank", 0.0) * 100, 15), "Network centrality"),
        ("meta_engagement_ratio", min(named.get("meta_engagement_ratio", 0.0) * 10, 8), "Engagement ratio"),
    ]
    score = _clamp(sum(c[1] for c in contributions))
    factors = [
        {"feature": name, "contribution": round(float(val), 3), "label": label}
        for name, val, label in contributions if val > 0
    ]
    factors.sort(key=lambda f: f["contribution"], reverse=True)
    return round(float(score), 2), factors[:8]


def _model_factors(payload, vector, named) -> list[dict]:
    """Top contributing features from the model's importances (global) aligned
    with this sample's non-zero values."""
    clf = payload["model"]
    names = payload.get("feature_names", FEATURE_NAMES)
    importances = None
    try:
        if hasattr(clf, "feature_importances_"):
            importances = list(clf.feature_importances_)
    except Exception:  # pragma: no cover
        importances = None
    if not importances:
        return []
    total = sum(importances) or 1.0
    items = []
    for name, imp, val in zip(names, importances, vector):
        if val == 0:
            continue
        items.append({
            "feature": name,
            "importance": round(float(imp) / total, 4),
            "value": round(float(val), 4),
        })
    items.sort(key=lambda x: x["importance"], reverse=True)
    return items[:8]


def predict(case_ctx: dict) -> dict:
    """Predict ML risk for a case context.

    Returns ``{ml_score: float[0-100], contributing_factors: [...], mode, backend}``.
    Always succeeds: with no model it returns a deterministic heuristic score.
    """
    fv = feature_vector(case_ctx or {})
    named = fv["named"]
    vector = fv["vector"]

    payload = _load_model()
    if payload is None:
        score, factors = _heuristic_score(named)
        record(_PROVIDER, "fallback", "no trained model; heuristic score")
        return {
            "ml_score": score,
            "contributing_factors": factors,
            "mode": "fallback",
            "backend": "heuristic",
            "model_version": None,
        }

    clf = payload["model"]
    # Align the vector to the model's persisted feature order.
    model_names = payload.get("feature_names", FEATURE_NAMES)
    aligned = [float(named.get(name, 0.0)) for name in model_names]
    try:
        if hasattr(clf, "predict_proba"):
            proba = clf.predict_proba([aligned])[0]
            p = float(proba[1]) if len(proba) > 1 else float(proba[0])
        else:  # pragma: no cover - GBC always has predict_proba
            p = float(clf.predict([aligned])[0])
        score = _clamp(p * 100.0)
    except Exception as exc:  # pragma: no cover - prediction failure
        logger.warning("model prediction failed, using heuristic: %s", exc)
        score, factors = _heuristic_score(named)
        return {
            "ml_score": score,
            "contributing_factors": factors,
            "mode": "fallback",
            "backend": "heuristic",
            "model_version": payload.get("version"),
        }

    record(_PROVIDER, "real", f"predict via {payload.get('backend')}")
    return {
        "ml_score": round(float(score), 2),
        "contributing_factors": _model_factors(payload, aligned, named),
        "mode": "real",
        "backend": payload.get("backend"),
        "model_version": payload.get("version"),
    }


# ---------------------------------------------------------------------------
# Hybrid blend
# ---------------------------------------------------------------------------
def hybrid_score(rule_score, ml_score, *, ml_weight: float | None = None) -> float:
    """Blend the deterministic rule score and the ML score into a single
    0-100 value. ``ml_weight`` defaults to env ``RISK_ML_WEIGHT`` (0.5).
    """
    try:
        rule_score = float(rule_score)
    except (TypeError, ValueError):
        rule_score = 0.0
    try:
        ml_score = float(ml_score)
    except (TypeError, ValueError):
        ml_score = 0.0

    if ml_weight is None:
        try:
            ml_weight = float(env("RISK_ML_WEIGHT", "0.5"))
        except ValueError:
            ml_weight = 0.5
    ml_weight = max(0.0, min(1.0, ml_weight))

    rule_score = _clamp(rule_score)
    ml_score = _clamp(ml_score)
    blended = (1.0 - ml_weight) * rule_score + ml_weight * ml_score
    return round(_clamp(blended), 2)


# ---------------------------------------------------------------------------
# Model info
# ---------------------------------------------------------------------------
def model_info() -> dict:
    payload = _load_model(force=True)
    libs = {
        "lightgbm": has_module("lightgbm"),
        "sklearn": has_module("sklearn"),
        "networkx": has_module("networkx"),
        "joblib": has_module("joblib"),
        "scipy": has_module("scipy"),
    }
    if payload is None:
        return {
            "status": "no_model",
            "mode": mode(),
            "model_version": _MODEL_VERSION,
            "model_path": model_path(),
            "feature_count": len(FEATURE_NAMES),
            "libraries": libs,
            "ml_weight": env("RISK_ML_WEIGHT", "0.5"),
        }
    return {
        "status": "loaded",
        "mode": "real",
        "backend": payload.get("backend"),
        "model_version": payload.get("version"),
        "trained_at": payload.get("trained_at"),
        "n_samples": payload.get("n_samples"),
        "n_positives": payload.get("n_positives"),
        "model_path": model_path(),
        "feature_count": len(payload.get("feature_names", FEATURE_NAMES)),
        "libraries": libs,
        "ml_weight": env("RISK_ML_WEIGHT", "0.5"),
    }

"""Machine-learning subpackage for the hybrid risk engine.

This package adds an ML scoring layer *on top of* the existing deterministic
rule weights. Nothing here imports a heavy / optional dependency at module
load time — every model library (LightGBM, scikit-learn, scipy, networkx,
joblib) is imported lazily inside functions and guarded with
``try/except ImportError`` so the lean base image always boots.
"""
from __future__ import annotations

__all__ = ["risk_model"]

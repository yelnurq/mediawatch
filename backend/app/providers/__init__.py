"""Production provider implementations (real ASR/OCR/detection/NER/geo/enrichment).

Each module exposes the same function signature the MVP pipeline already calls,
selecting a real backend when its dependency is available (see app.capabilities)
and otherwise delegating to the heuristic fallback in app.pipeline.
"""

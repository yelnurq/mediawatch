"""Tests for the OCR provider.

These pass WITHOUT paddleocr / paddlepaddle / pytesseract installed (asserting
graceful empty ``disabled`` fallback), and exercise the real & fallback branches
by monkeypatching the backends. The ocr_results table is registered against an
in-memory SQLite engine to confirm the model is valid.
"""
from __future__ import annotations

import importlib

import pytest

ocr = importlib.import_module("app.providers.ocr")


# ---------------------------------------------------------------------------
# Disabled / empty fallback (no deps installed)
# ---------------------------------------------------------------------------
def test_mode_disabled_without_deps(monkeypatch):
    monkeypatch.setattr(ocr, "has_module", lambda *a, **k: False)
    assert ocr.mode() == "disabled"


def test_run_empty_without_any_dep(monkeypatch):
    monkeypatch.setattr(ocr, "has_module", lambda *a, **k: False)
    result = ocr.run_ocr_image("/nonexistent/frame.png")
    assert result == []
    assert isinstance(result, list)


def test_run_empty_when_tesseract_binary_missing(monkeypatch):
    # pytesseract present but its backend returns None (binary/lang missing).
    monkeypatch.setattr(
        ocr, "has_module", lambda *names: names == ("pytesseract",)
    )
    monkeypatch.setattr(ocr, "_run_tesseract", lambda p: None)
    assert ocr.run_ocr_image("/x.png") == []


# ---------------------------------------------------------------------------
# Mode detection
# ---------------------------------------------------------------------------
def test_mode_real_with_paddle(monkeypatch):
    monkeypatch.setattr(
        ocr, "has_module", lambda *names: set(names) == {"paddleocr", "paddle"}
    )
    assert ocr.mode() == "real"


def test_mode_fallback_with_tesseract(monkeypatch):
    monkeypatch.setattr(
        ocr, "has_module", lambda *names: names == ("pytesseract",)
    )
    assert ocr.mode() == "fallback"


# ---------------------------------------------------------------------------
# Geometry helper
# ---------------------------------------------------------------------------
def test_quad_to_xywh():
    quad = [[10, 20], [50, 20], [50, 60], [10, 60]]
    assert ocr._quad_to_xywh(quad) == [10, 20, 40, 40]


def test_quad_to_xywh_garbage():
    assert ocr._quad_to_xywh("not-a-quad") == [0, 0, 0, 0]


# ---------------------------------------------------------------------------
# Real (paddle) branch — monkeypatched engine
# ---------------------------------------------------------------------------
class _FakePaddle:
    def ocr(self, image_path, cls=True):
        return [
            [
                [[[10, 20], [110, 20], [110, 50], [10, 50]], ("Guaranteed 500%", 0.98)],
                [[[10, 60], [90, 60], [90, 90], [10, 90]], ("t.me/scam", 0.91)],
                [[[0, 0], [1, 1], [1, 1], [0, 0]], ("   ", 0.5)],  # blank -> dropped
            ]
        ]


def test_run_real_paddle_branch(monkeypatch):
    monkeypatch.setattr(
        ocr, "has_module", lambda *names: set(names) == {"paddleocr", "paddle"}
        if len(names) == 2 else False
    )
    monkeypatch.setattr(ocr, "_get_paddle", lambda: _FakePaddle())
    captured = {}
    monkeypatch.setattr(
        ocr, "record", lambda *a, **k: captured.update({"mode": a[1]})
    )

    out = ocr.run_ocr_image("/frame.png")
    assert captured["mode"] == "real"
    assert len(out) == 2
    assert out[0]["text"] == "Guaranteed 500%"
    assert out[0]["confidence"] == 0.98
    assert out[0]["bbox"] == [10, 20, 100, 30]


# ---------------------------------------------------------------------------
# Fallback (tesseract) branch — monkeypatched module
# ---------------------------------------------------------------------------
def test_run_tesseract_branch(monkeypatch):
    import sys
    import types

    fake_pt = types.ModuleType("pytesseract")

    class _Output:
        DICT = "dict"

    fake_pt.Output = _Output

    class _TNF(Exception):
        pass

    fake_pt.TesseractNotFoundError = _TNF
    fake_pt.image_to_data = lambda img, lang=None, output_type=None: {
        "text": ["", "Win", "money"],
        "conf": ["-1", "95", "88"],
        "left": [0, 5, 40],
        "top": [0, 6, 6],
        "width": [0, 30, 50],
        "height": [0, 12, 12],
    }

    fake_pil = types.ModuleType("PIL")
    fake_image = types.ModuleType("PIL.Image")

    class _Img:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    fake_image.open = lambda p: _Img()
    fake_pil.Image = fake_image

    monkeypatch.setitem(sys.modules, "pytesseract", fake_pt)
    monkeypatch.setitem(sys.modules, "PIL", fake_pil)
    monkeypatch.setitem(sys.modules, "PIL.Image", fake_image)

    # paddle absent, pytesseract present.
    monkeypatch.setattr(
        ocr, "has_module", lambda *names: names == ("pytesseract",)
    )
    captured = {}
    monkeypatch.setattr(
        ocr, "record", lambda *a, **k: captured.update({"mode": a[1]})
    )

    out = ocr.run_ocr_image("/frame.png")
    assert captured["mode"] == "fallback"
    # The empty-conf=-1 row is dropped; two real words remain.
    assert len(out) == 2
    assert out[0]["text"] == "Win"
    assert out[0]["confidence"] == 0.95
    assert out[0]["bbox"] == [5, 6, 30, 12]


# ---------------------------------------------------------------------------
# Model registers & is usable on an in-memory DB
# ---------------------------------------------------------------------------
def test_ocr_results_table():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base
    import app.models  # noqa: F401 — register cases table for FK
    from app.models_ocr import OcrResult

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, future=True)
    db = Session()
    try:
        row = OcrResult(
            case_id=None,
            frame="frame_0001.png",
            text="Guaranteed 500%",
            confidence=0.98,
            bbox=[10, 20, 100, 30],
        )
        db.add(row)
        db.commit()
        got = db.query(OcrResult).first()
        assert got.text == "Guaranteed 500%"
        assert got.bbox == [10, 20, 100, 30]
        assert got.confidence == 0.98
    finally:
        db.close()

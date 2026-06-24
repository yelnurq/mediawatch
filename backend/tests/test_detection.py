"""Tests for object detection, face detection and face search.

These pass WITHOUT ultralytics / insightface / onnxruntime / opencv installed
(asserting graceful disabled fallback), and exercise the real branches via
monkeypatched models. Tables are registered against an in-memory SQLite engine.
"""
from __future__ import annotations

import importlib

detection = importlib.import_module("app.providers.detection")
faces = importlib.import_module("app.providers.faces")


# ---------------------------------------------------------------------------
# detection provider — disabled fallback
# ---------------------------------------------------------------------------
def test_detection_mode_disabled_without_deps(monkeypatch):
    monkeypatch.setattr(detection, "has_module", lambda *a, **k: False)
    assert detection.mode() == "disabled"


def test_detection_empty_without_deps(monkeypatch):
    monkeypatch.setattr(detection, "has_module", lambda *a, **k: False)
    out = detection.detect_objects_image("/nonexistent.png")
    assert out == []


def test_detection_disabled_when_model_missing(monkeypatch):
    monkeypatch.setattr(detection, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(detection, "_get_model", lambda: None)
    assert detection.detect_objects_image("/x.png") == []


# ---------------------------------------------------------------------------
# detection — label mapping
# ---------------------------------------------------------------------------
def test_canonical_label_coco():
    assert detection._canonical_label("cell phone") == "phone"
    assert detection._canonical_label("person") == "face"


def test_canonical_label_custom():
    assert detection._canonical_label("banknote") == "money"
    assert detection._canonical_label("QR_Code") == "qr_code"
    assert detection._canonical_label("Bitcoin") == "crypto_logo"


def test_canonical_label_unknown():
    assert detection._canonical_label("traffic light") is None


# ---------------------------------------------------------------------------
# detection — real branch monkeypatched
# ---------------------------------------------------------------------------
class _FakeBox:
    def __init__(self, cls_id, conf, xyxy):
        self.cls = [cls_id]
        self.conf = [conf]
        self.xyxy = [xyxy]


class _FakeResult:
    names = {0: "cell phone", 1: "money", 2: "traffic light"}

    def __init__(self):
        self.boxes = [
            _FakeBox(0, 0.91, [10, 20, 110, 80]),  # phone
            _FakeBox(1, 0.88, [0, 0, 50, 50]),  # money
            _FakeBox(2, 0.95, [1, 1, 2, 2]),  # unmapped -> dropped
        ]


class _FakeModel:
    def predict(self, path, verbose=False, conf=0.25):
        return [_FakeResult()]


def test_detection_real_branch(monkeypatch):
    monkeypatch.setattr(detection, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(detection, "_get_model", lambda: _FakeModel())
    captured = {}
    monkeypatch.setattr(
        detection, "record", lambda *a, **k: captured.update({"mode": a[1]})
    )
    out = detection.detect_objects_image("/frame.png")
    assert captured["mode"] == "real"
    labels = {d["label"] for d in out}
    assert labels == {"phone", "money"}
    phone = next(d for d in out if d["label"] == "phone")
    assert phone["bbox"] == [10, 20, 100, 60]
    assert phone["confidence"] == 0.91


# ---------------------------------------------------------------------------
# faces provider — disabled fallback
# ---------------------------------------------------------------------------
def test_faces_mode_disabled_without_deps(monkeypatch):
    monkeypatch.setattr(faces, "has_module", lambda *a, **k: False)
    assert faces.mode() == "disabled"


def test_faces_empty_without_deps(monkeypatch):
    monkeypatch.setattr(faces, "has_module", lambda *a, **k: False)
    out = faces.detect_faces("/nonexistent.png")
    assert out == {"count": 0, "faces": [], "embeddings": []}


def test_faces_disabled_when_model_missing(monkeypatch):
    monkeypatch.setattr(faces, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(faces, "_get_app", lambda: None)
    out = faces.detect_faces("/x.png")
    assert out["count"] == 0


# ---------------------------------------------------------------------------
# faces provider — real branch monkeypatched
# ---------------------------------------------------------------------------
class _FakeFace:
    def __init__(self):
        self.bbox = [10, 20, 60, 80]
        self.det_score = 0.97
        self.normed_embedding = [0.1, 0.2, 0.3, 0.4]


class _FakeAnalyzer:
    def get(self, img):
        return [_FakeFace(), _FakeFace()]


def test_faces_real_branch(monkeypatch):
    import sys
    import types

    fake_cv2 = types.ModuleType("cv2")
    fake_cv2.imread = lambda p: [[0]]  # truthy non-None "image"
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)

    monkeypatch.setattr(faces, "has_module", lambda *a, **k: True)
    monkeypatch.setattr(faces, "_get_app", lambda: _FakeAnalyzer())
    captured = {}
    monkeypatch.setattr(
        faces, "record", lambda *a, **k: captured.update({"mode": a[1]})
    )
    out = faces.detect_faces("/frame.png")
    assert captured["mode"] == "real"
    assert out["count"] == 2
    assert out["faces"][0]["bbox"] == [10, 20, 50, 60]
    assert out["faces"][0]["det_score"] == 0.97
    assert len(out["embeddings"]) == 2
    assert out["embeddings"][0] == [0.1, 0.2, 0.3, 0.4]


# ---------------------------------------------------------------------------
# Tables register & are usable on an in-memory DB
# ---------------------------------------------------------------------------
def _memory_db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base
    import app.models  # noqa: F401 — register cases table for FK
    import app.models_detection  # noqa: F401

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, future=True)
    return Session()


def test_detection_tables():
    from app.models_detection import Detection, FaceRecord

    db = _memory_db()
    try:
        db.add(
            Detection(
                case_id=None,
                label="money",
                confidence=0.88,
                bbox=[0, 0, 50, 50],
                frame="frame_0001.png",
            )
        )
        db.add(
            FaceRecord(
                case_id=None,
                embedding=[0.1, 0.2, 0.3],
                bbox=[10, 20, 50, 60],
                det_score=0.97,
            )
        )
        db.commit()
        det = db.query(Detection).first()
        assert det.label == "money"
        assert det.bbox == [0, 0, 50, 50]
        face = db.query(FaceRecord).first()
        assert face.embedding == [0.1, 0.2, 0.3]
    finally:
        db.close()


# ---------------------------------------------------------------------------
# faces search router
# ---------------------------------------------------------------------------
def test_face_search_with_embedding():
    from app.routers.faces import FaceSearchRequest, search_faces
    from app.models_detection import FaceRecord

    db = _memory_db()
    try:
        db.add(FaceRecord(case_id="c1", embedding=[1.0, 0.0, 0.0], bbox=[0, 0, 1, 1], det_score=0.9))
        db.add(FaceRecord(case_id="c2", embedding=[0.0, 1.0, 0.0], bbox=[0, 0, 1, 1], det_score=0.9))
        db.add(FaceRecord(case_id="c3", embedding=[0.9, 0.1, 0.0], bbox=[0, 0, 1, 1], det_score=0.9))
        db.commit()

        req = FaceSearchRequest(embedding=[1.0, 0.0, 0.0], top_k=2)
        out = search_faces(req, db)
        assert out["status"] == "ok"
        assert out["results"]
        # First result is the identical vector (sim ~1.0).
        assert out["results"][0]["case_id"] == "c1"
        assert out["results"][0]["similarity"] >= out["results"][-1]["similarity"]
    finally:
        db.close()


def test_face_search_by_case_id():
    from app.routers.faces import FaceSearchRequest, search_faces
    from app.models_detection import FaceRecord

    db = _memory_db()
    try:
        db.add(FaceRecord(case_id="query", embedding=[1.0, 0.0, 0.0], bbox=[0, 0, 1, 1], det_score=0.9))
        db.add(FaceRecord(case_id="other", embedding=[0.95, 0.05, 0.0], bbox=[0, 0, 1, 1], det_score=0.9))
        db.commit()

        req = FaceSearchRequest(case_id="query")
        out = search_faces(req, db)
        assert out["status"] == "ok"
        # The query case is excluded; only 'other' remains.
        assert all(r["case_id"] != "query" for r in out["results"])
        assert out["results"][0]["case_id"] == "other"
    finally:
        db.close()


def test_face_search_requires_input():
    from app.routers.faces import FaceSearchRequest, search_faces

    db = _memory_db()
    try:
        out = search_faces(FaceSearchRequest(), db)
        assert out["status"] == "error"
    finally:
        db.close()

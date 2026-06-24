"""Tests for the ASR (speech-to-text) provider.

These pass WITHOUT the optional heavy deps (faster-whisper / openai-whisper)
installed: they assert the graceful fallback, and assert the real branch when
the engine is monkeypatched in.
"""
from __future__ import annotations

import sys
import types

import pytest

from app.providers import asr


def test_mode_fallback_without_engine(monkeypatch):
    monkeypatch.setattr(asr, "has_module", lambda *names: False)
    assert asr.mode() == "fallback"


def test_transcribe_missing_media_returns_fallback(tmp_path):
    result = asr.transcribe(str(tmp_path / "does-not-exist.wav"))
    assert result["mode"] == "fallback"
    assert result["transcript"] == ""
    assert result["segments"] == []
    assert result["confidence"] == 0.0
    assert result["engine"] == "none"


def test_transcribe_no_engine_returns_fallback(tmp_path, monkeypatch):
    media = tmp_path / "clip.wav"
    media.write_bytes(b"RIFF....WAVE")  # presence only; never decoded in fallback
    monkeypatch.setattr(asr, "has_module", lambda *names: False)
    result = asr.transcribe(str(media))
    assert result["mode"] == "fallback"
    assert result["engine"] == "none"


def test_extract_audio_missing_input_returns_none(tmp_path):
    assert asr.extract_audio(str(tmp_path / "nope.mp4")) is None


def test_extract_audio_ffmpeg_absent_returns_none(tmp_path, monkeypatch):
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00\x00\x00")
    monkeypatch.setenv("FFMPEG_BIN", "definitely-not-a-real-ffmpeg-binary-xyz")
    assert asr.extract_audio(str(media)) is None


def test_logprob_to_conf():
    assert asr._logprob_to_conf(None) == 0.0
    assert asr._logprob_to_conf(0.0) == pytest.approx(1.0)
    mid = asr._logprob_to_conf(-0.5)
    assert 0.0 < mid < 1.0


def test_transcribe_real_branch_faster_whisper(tmp_path, monkeypatch):
    """Monkeypatch a fake faster_whisper module and assert the real branch."""
    media = tmp_path / "clip.wav"
    media.write_bytes(b"RIFF....WAVE")

    class _Seg:
        def __init__(self, start, end, text, avg_logprob):
            self.start = start
            self.end = end
            self.text = text
            self.avg_logprob = avg_logprob

    class _Info:
        language = "en"

    class _FakeModel:
        def __init__(self, *a, **k):
            pass

        def transcribe(self, path, **k):
            segs = [
                _Seg(0.0, 1.5, "hello there", -0.2),
                _Seg(1.5, 3.0, "general kenobi", -0.4),
            ]
            return iter(segs), _Info()

    fake_mod = types.ModuleType("faster_whisper")
    fake_mod.WhisperModel = _FakeModel
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_mod)
    monkeypatch.setattr(
        asr, "has_module", lambda *names: "faster_whisper" in names
    )

    result = asr.transcribe(str(media))
    assert result["mode"] == "real"
    assert result["engine"].startswith("faster-whisper:")
    assert "hello there" in result["transcript"]
    assert "general kenobi" in result["transcript"]
    assert len(result["segments"]) == 2
    assert result["segments"][0]["text"] == "hello there"
    assert 0.0 < result["confidence"] <= 1.0
    assert result["language"] == "en"


def test_transcribe_real_branch_openai_whisper(tmp_path, monkeypatch):
    """Fallback to openai-whisper when faster-whisper is absent."""
    media = tmp_path / "clip.wav"
    media.write_bytes(b"RIFF....WAVE")

    class _FakeModel:
        def transcribe(self, path, **k):
            return {
                "text": "spoken words here",
                "language": "kk",
                "segments": [
                    {"start": 0.0, "end": 2.0, "text": "spoken words here",
                     "avg_logprob": -0.3},
                ],
            }

    fake_mod = types.ModuleType("whisper")
    fake_mod.load_model = lambda *a, **k: _FakeModel()
    monkeypatch.setitem(sys.modules, "whisper", fake_mod)
    monkeypatch.setattr(asr, "has_module", lambda *names: "whisper" in names)

    result = asr.transcribe(str(media))
    assert result["mode"] == "real"
    assert result["engine"].startswith("openai-whisper:")
    assert result["transcript"] == "spoken words here"
    assert result["language"] == "kk"
    assert len(result["segments"]) == 1

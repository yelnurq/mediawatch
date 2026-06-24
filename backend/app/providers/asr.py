"""Automatic speech recognition (ASR) provider.

Real speech-to-text via faster-whisper (CTranslate2) when installed, falling
back to openai-whisper, and finally to a graceful no-op that returns an empty
transcript. Every heavy dependency is imported lazily inside the functions so
the base image stays lean and always boots.

Public surface:
    transcribe(media_path) -> dict(transcript, segments, confidence, engine, mode)
    extract_audio(video_path) -> str | None   (ffmpeg, lazy/graceful)
    mode() -> "real" | "fallback"
"""
from __future__ import annotations

import logging
import math
import os
import subprocess
import tempfile

from app.capabilities import env, has_module, record

logger = logging.getLogger("amw.providers.asr")

_PROVIDER = "asr-whisper"


def _model_name() -> str:
    return env("WHISPER_MODEL", "large-v3")


def _device() -> str:
    return env("WHISPER_DEVICE", "auto")


def _compute_type() -> str:
    # int8 is the most portable / lowest-memory default and works on CPU & GPU.
    return env("WHISPER_COMPUTE_TYPE", "int8")


def mode() -> str:
    """Return the mode the provider *would* run in given the environment."""
    if env("ASR_API_ONLY", "1") == "1":
        # API-only (RAM-constrained / no-GPU box): Whisper API via the vision provider.
        return "real" if env("OPENAI_API_KEY") else "fallback"
    if has_module("faster_whisper") or has_module("whisper"):
        return "real"
    return "fallback"


# ---------------------------------------------------------------------------
# Audio extraction (ffmpeg)
# ---------------------------------------------------------------------------
def extract_audio(video_path: str) -> str | None:
    """Extract a 16kHz mono WAV from a video using ffmpeg.

    Returns the path to the temporary WAV file, or ``None`` if ffmpeg is not
    available, the input is missing, or extraction fails. Never raises.
    """
    if not video_path or not os.path.exists(video_path):
        logger.warning("extract_audio: input not found: %s", video_path)
        return None

    ffmpeg_bin = env("FFMPEG_BIN", "ffmpeg")
    try:
        fd, out_path = tempfile.mkstemp(suffix=".wav", prefix="amw_asr_")
        os.close(fd)
    except OSError as exc:
        logger.warning("extract_audio: could not create temp file: %s", exc)
        return None

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        video_path,
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "wav",
        out_path,
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=int(env("FFMPEG_TIMEOUT", "1800")),
            check=False,
        )
    except (FileNotFoundError, OSError) as exc:
        logger.info("extract_audio: ffmpeg unavailable (%s)", exc)
        _safe_unlink(out_path)
        return None
    except subprocess.TimeoutExpired:
        logger.warning("extract_audio: ffmpeg timed out for %s", video_path)
        _safe_unlink(out_path)
        return None

    if proc.returncode != 0 or not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        logger.warning(
            "extract_audio: ffmpeg failed (rc=%s): %s",
            proc.returncode,
            (proc.stderr or b"").decode("utf-8", "replace")[-500:],
        )
        _safe_unlink(out_path)
        return None

    return out_path


def _safe_unlink(path: str | None) -> None:
    if not path:
        return
    try:
        os.unlink(path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Transcription
# ---------------------------------------------------------------------------
def _fallback(reason: str) -> dict:
    record(_PROVIDER, "fallback", reason)
    return {
        "transcript": "",
        "segments": [],
        "confidence": 0.0,
        "engine": "none",
        "mode": "fallback",
    }


def transcribe(media_path: str) -> dict:
    """Transcribe an audio/video file to text.

    Tries faster-whisper, then openai-whisper, then a graceful fallback.
    Accepts a video file directly (ffmpeg extraction happens upstream where
    needed); faster-whisper / whisper both decode media via their bundled
    ffmpeg bindings, so a video path also works when those bindings exist.
    """
    if not media_path or not os.path.exists(media_path):
        return _fallback(f"media not found: {media_path}")

    # 1) Local Ollama ASR — PRIMARY only when a whisper-capable tag is actually present.
    # Ollama ships no speech-to-text model by default (mistral=text, llava=vision), so this
    # returns None and falls through to the OpenAI Whisper API below in the usual deployment.
    ollama_result = _transcribe_ollama(media_path)
    if ollama_result is not None:
        return ollama_result

    # API-only mode (default): route audio through the OpenAI Whisper API instead of
    # loading a multi-GB local model that would OOM a small no-GPU box. Set
    # ASR_API_ONLY=0 only where a GPU / ample RAM is available.
    if env("ASR_API_ONLY", "1") == "1":
        result = _transcribe_api(media_path)
        if result is not None:
            return result
        return _fallback("api ASR unavailable (ASR_API_ONLY set; not loading local model)")

    if has_module("faster_whisper"):
        result = _transcribe_faster_whisper(media_path)
        if result is not None:
            return result

    if has_module("whisper"):
        result = _transcribe_openai_whisper(media_path)
        if result is not None:
            return result

    return _fallback("no ASR engine installed (faster-whisper / openai-whisper)")


def _transcribe_ollama(media_path: str) -> dict | None:
    """Optional local ASR via Ollama.

    Ollama has no speech-to-text model in a default install, so this is gated on an
    explicitly whisper-tagged model being present in /api/tags (via OLLAMA_WHISPER_MODEL or
    a 'whisper*' tag). When absent — the normal case — it returns None immediately so the
    OpenAI Whisper API stays the real ASR engine. Never raises.
    """
    from app.providers import ollama

    if not ollama.configured() or not ollama.has_whisper_model():
        return None
    want = (env("OLLAMA_WHISPER_MODEL", "") or "").strip()
    model = want or next((n for n in ollama.available_models() if "whisper" in n.lower()), "")
    if not model:
        return None

    audio_path = extract_audio(media_path) or media_path
    cleanup = audio_path != media_path
    try:
        with open(audio_path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        logger.warning("ollama ASR: cannot read audio %s: %s", audio_path, exc)
        return None
    finally:
        if cleanup:
            _safe_unlink(audio_path)
    if not data:
        return None

    text = ollama.generate(
        model, "Transcribe the audio verbatim. Return only the transcript text.",
        images=[data], fmt=None, timeout=float(env("OLLAMA_ASR_TIMEOUT", "30")),
    )
    transcript = (text or "").strip()
    if not transcript:
        return None
    record(_PROVIDER, "real", f"ollama-asr model={model}")
    return {
        "transcript": transcript,
        "segments": [],
        "confidence": 0.6 if transcript else 0.0,
        "engine": f"ollama:{model}",
        "mode": "real",
    }


def _transcribe_api(media_path: str) -> dict | None:
    """API-only ASR: ffmpeg-extract a small WAV → OpenAI Whisper API (whisper-1).

    Loads no local model. Returns ``None`` when the API is unavailable (no key)
    so the caller falls back gracefully rather than touching a local engine.
    """
    from app.providers import vision

    if not vision.available():
        return None

    audio_path = extract_audio(media_path) or media_path
    cleanup = audio_path != media_path
    data = b""
    try:
        with open(audio_path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        logger.warning("api ASR: cannot read audio %s: %s", audio_path, exc)
        return None
    finally:
        if cleanup:
            _safe_unlink(audio_path)

    if not data:
        return None
    r = vision.transcribe_audio(data, os.path.basename(audio_path) or "audio.wav")
    if not r or r.get("mode") != "real":
        return None
    transcript = (r.get("text") or "").strip()
    record(_PROVIDER, "real", f"whisper-api lang={r.get('language', '')}")
    return {
        "transcript": transcript,
        "segments": [],
        "confidence": 0.9 if transcript else 0.0,
        "engine": "whisper-api:whisper-1",
        "language": r.get("language", "") or "",
        "mode": "real",
    }


def _transcribe_faster_whisper(media_path: str) -> dict | None:
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError as exc:  # pragma: no cover - guarded by has_module
        logger.info("faster-whisper import failed: %s", exc)
        return None

    model_name = _model_name()
    device = _device()
    compute_type = _compute_type()

    try:
        model = WhisperModel(model_name, device=device, compute_type=compute_type)
    except Exception as exc:  # noqa: BLE001 - model download / device errors
        logger.warning(
            "faster-whisper model '%s' (device=%s) failed to load: %s",
            model_name,
            device,
            exc,
        )
        return None

    try:
        segments_iter, info = model.transcribe(media_path, beam_size=5)
        segments: list[dict] = []
        logprobs: list[float] = []
        for seg in segments_iter:
            seg_conf = _logprob_to_conf(getattr(seg, "avg_logprob", None))
            segments.append(
                {
                    "start": round(float(seg.start), 3),
                    "end": round(float(seg.end), 3),
                    "text": (seg.text or "").strip(),
                    "confidence": round(seg_conf, 4),
                }
            )
            avg_lp = getattr(seg, "avg_logprob", None)
            if avg_lp is not None:
                logprobs.append(float(avg_lp))
    except Exception as exc:  # noqa: BLE001 - decode failures
        logger.warning("faster-whisper transcription failed: %s", exc)
        return None

    transcript = " ".join(s["text"] for s in segments if s["text"]).strip()
    confidence = (
        round(_logprob_to_conf(sum(logprobs) / len(logprobs)), 4) if logprobs else 0.0
    )
    language = getattr(info, "language", "") or ""

    record(
        _PROVIDER,
        "real",
        f"faster-whisper model={model_name} device={device} lang={language}",
    )
    return {
        "transcript": transcript,
        "segments": segments,
        "confidence": confidence,
        "engine": f"faster-whisper:{model_name}",
        "language": language,
        "mode": "real",
    }


def _transcribe_openai_whisper(media_path: str) -> dict | None:
    try:
        import whisper  # type: ignore
    except ImportError as exc:  # pragma: no cover - guarded by has_module
        logger.info("openai-whisper import failed: %s", exc)
        return None

    model_name = _model_name()
    # openai-whisper uses different model identifiers; large-v3 is valid there too.
    try:
        device = _device()
        load_kwargs = {} if device in ("", "auto") else {"device": device}
        model = whisper.load_model(model_name, **load_kwargs)
    except Exception as exc:  # noqa: BLE001
        logger.warning("openai-whisper model '%s' failed to load: %s", model_name, exc)
        return None

    try:
        result = model.transcribe(media_path)
    except Exception as exc:  # noqa: BLE001
        logger.warning("openai-whisper transcription failed: %s", exc)
        return None

    raw_segments = result.get("segments", []) or []
    segments: list[dict] = []
    logprobs: list[float] = []
    for seg in raw_segments:
        avg_lp = seg.get("avg_logprob")
        seg_conf = _logprob_to_conf(avg_lp)
        segments.append(
            {
                "start": round(float(seg.get("start", 0.0)), 3),
                "end": round(float(seg.get("end", 0.0)), 3),
                "text": (seg.get("text") or "").strip(),
                "confidence": round(seg_conf, 4),
            }
        )
        if avg_lp is not None:
            logprobs.append(float(avg_lp))

    transcript = (result.get("text") or "").strip()
    confidence = (
        round(_logprob_to_conf(sum(logprobs) / len(logprobs)), 4) if logprobs else 0.0
    )
    language = result.get("language", "") or ""

    record(_PROVIDER, "real", f"openai-whisper model={model_name} lang={language}")
    return {
        "transcript": transcript,
        "segments": segments,
        "confidence": confidence,
        "engine": f"openai-whisper:{model_name}",
        "language": language,
        "mode": "real",
    }


def _logprob_to_conf(avg_logprob: float | None) -> float:
    """Map a Whisper average log-probability to a 0..1 confidence score.

    avg_logprob is the mean per-token log probability (<= 0). exp() maps it back
    to a probability in (0, 1]. ``None`` yields a neutral 0.0.
    """
    if avg_logprob is None:
        return 0.0
    try:
        return max(0.0, min(1.0, math.exp(float(avg_logprob))))
    except (ValueError, OverflowError):
        return 0.0

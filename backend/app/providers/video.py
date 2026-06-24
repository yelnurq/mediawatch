"""Видео-конвейер (§6): нарезка кадров + извлечение аудио и ASR + покадровый
семантический анализ (Vision/OCR/QR), собранные в сцены-таймлайн и агрегаты.

Capability-gated: требует opencv (cv2) для кадров и ffmpeg для аудио. При
отсутствии деградирует (mode='fallback') и НИКОГДА не бросает исключения.

Семантическую детекцию (интерфейсы казино, инвест-кабинеты, скрины выплат, QR,
платёжные реквизиты) выполняет OpenAI Vision по ключевым кадрам — это точнее для
доменных объектов, чем generic-детектор объектов, и не тянет тяжёлый torch.
"""
from __future__ import annotations

import logging
import os
import tempfile

from app.capabilities import has_module, record

logger = logging.getLogger("amw.video")
_PROVIDER = "video"

VIDEO_EXTS = (".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".mpeg", ".mpg")
_VISION_FRAME_CAP = 4  # сколько кадров отдать в (платный) Vision


def available() -> bool:
    return has_module("cv2")


def mode() -> str:
    m = "real" if has_module("cv2") else "fallback"
    record(_PROVIDER, m, "cv2 + ffmpeg" if m == "real" else "opencv-python не установлен")
    return m


def is_video(filename: str, content_type: str) -> bool:
    ct = (content_type or "").lower()
    fn = (filename or "").lower()
    return ct.startswith("video/") or fn.endswith(VIDEO_EXTS)


def _sample_frames(path: str, max_frames: int = 6) -> tuple[list[tuple[float, bytes]], float]:
    """Вернуть [(timestamp_seconds, jpeg_bytes)] равномерно по длительности + длительность."""
    try:
        import cv2
    except Exception as exc:  # noqa: BLE001
        logger.warning("cv2 unavailable: %s", exc)
        return [], 0.0

    import base64

    def _encode(frame) -> tuple[bytes, str]:
        """Возвращает (full_jpeg для Vision/OCR, data-URI миниатюры для хранения)."""
        ok_full, buf = cv2.imencode(".jpg", frame)
        full = buf.tobytes() if ok_full else b""
        thumb = ""
        try:
            h, w = frame.shape[:2]
            tw = 480
            small = cv2.resize(frame, (tw, max(1, int(h * tw / w)))) if w > tw else frame
            ok_t, tbuf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 55])
            if ok_t:
                thumb = "data:image/jpeg;base64," + base64.b64encode(tbuf.tobytes()).decode()
        except Exception:  # noqa: BLE001
            pass
        return full, thumb

    out: list[tuple[float, bytes, str]] = []
    dur = 0.0
    cap = None
    try:
        cap = cv2.VideoCapture(path)
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = (total / fps) if fps else 0.0

        if total > 0:
            step = max(1, total // max_frames)
            idxs = list(range(0, total, step))[:max_frames]
            for i in idxs:
                cap.set(cv2.CAP_PROP_POS_FRAMES, i)
                ok, frame = cap.read()
                if not ok:
                    continue
                full, thumb = _encode(frame)
                if full:
                    out.append((round(i / fps, 1) if fps else 0.0, full, thumb))
        else:
            # Поток без счётчика кадров — читаем последовательно с прореживанием.
            grabbed = 0
            idx = 0
            while grabbed < max_frames:
                ok, frame = cap.read()
                if not ok:
                    break
                if idx % 30 == 0:
                    full, thumb = _encode(frame)
                    if full:
                        out.append((round(idx / fps, 1) if fps else 0.0, full, thumb))
                        grabbed += 1
                idx += 1
    except Exception as exc:  # noqa: BLE001
        logger.warning("frame sampling failed: %s", exc)
    finally:
        if cap is not None:
            try:
                cap.release()
            except Exception:  # noqa: BLE001
                pass
    return out, dur


def _frame_ocr_local(jpeg: bytes) -> str:
    """Локальный OCR кадра через tesseract-провайдер (fallback к Vision)."""
    fp = None
    try:
        from app.providers import ocr as _ocr

        fd, fp = tempfile.mkstemp(suffix=".jpg", prefix="amw_frame_")
        os.write(fd, jpeg)
        os.close(fd)
        rows = _ocr.run_ocr_image(fp)
        return " ".join((r.get("text") or "") for r in rows).strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("frame ocr failed: %s", exc)
        return ""
    finally:
        if fp:
            try:
                os.remove(fp)
            except Exception:  # noqa: BLE001
                pass


def analyze_video(data: bytes, filename: str = "upload.mp4") -> dict:
    """Полный разбор видео: кадры → Vision/OCR/QR, аудио → ASR, сборка таймлайна.

    Возвращает dict (см. base ниже). Никогда не бросает.
    """
    base: dict = {
        "mode": "fallback", "transcript": "", "ocr_text": "",
        "objects": [], "brands": [], "qr_links": [], "is_fake_payout": False,
        "scene_timeline": [], "audio_markers": [], "duration": 0.0,
        "frames_analyzed": 0, "visual_fraud": False,
    }
    if not data or not has_module("cv2"):
        return base

    tmp = None
    try:
        suffix = os.path.splitext(filename)[1] or ".mp4"
        fd, tmp = tempfile.mkstemp(suffix=suffix, prefix="amw_vid_")
        os.write(fd, data)
        os.close(fd)

        frames, dur = _sample_frames(tmp, max_frames=6)
        base["duration"] = round(dur, 1)

        # --- Аудио → ASR (faster-whisper локально; иначе OpenAI Whisper) ---
        transcript = ""
        audio_markers: list[dict] = []
        try:
            from app.providers import asr

            wav = asr.extract_audio(tmp)
            if wav:
                tr = asr.transcribe(wav)
                transcript = (tr.get("transcript") or "").strip()
                for seg in (tr.get("segments") or [])[:40]:
                    txt = (seg.get("text") or "").strip()
                    if txt:
                        audio_markers.append(
                            {"timestamp_seconds": int(seg.get("start", 0) or 0), "text": txt}
                        )
                try:
                    os.remove(wav)
                except Exception:  # noqa: BLE001
                    pass
        except Exception as exc:  # noqa: BLE001
            logger.warning("video asr failed: %s", exc)

        if not transcript:
            try:
                from app.providers import vision as _v

                if _v.available():
                    r = _v.transcribe_audio(data, filename)
                    transcript = (r.get("text") or "").strip()
            except Exception as exc:  # noqa: BLE001
                logger.warning("video openai-asr fallback failed: %s", exc)

        # --- Покадровый семантический анализ ---
        try:
            from app.providers import vision as _vis

            vis_ok = _vis.available()
        except Exception:  # noqa: BLE001
            _vis = None
            vis_ok = False

        scene: list[dict] = []
        all_ocr: list[str] = []
        objects: set[str] = set()
        brands: set[str] = set()
        qr: set[str] = set()
        fake_payout = False

        for n, (ts, fb, thumb) in enumerate(frames):
            f_ocr = ""
            f_objs: list[str] = []
            if vis_ok and _vis is not None and n < _VISION_FRAME_CAP:
                try:
                    res = _vis.analyze_image(fb, "image/jpeg")
                    f_ocr = (res.get("ocr_text") or "").strip()
                    f_objs = [str(o) for o in (res.get("objects") or [])]
                    for b in (res.get("brands") or []):
                        brands.add(str(b))
                    if res.get("is_fake_payout"):
                        fake_payout = True
                except Exception as exc:  # noqa: BLE001
                    logger.warning("frame vision failed: %s", exc)
            if not f_ocr:
                f_ocr = _frame_ocr_local(fb)

            # QR-коды в кадре — воронка трафика.
            try:
                from app.providers import qrdecode

                for link in qrdecode.decode(fb):
                    qr.add(link)
            except Exception:  # noqa: BLE001
                pass

            for o in f_objs:
                objects.add(o)
            if f_ocr:
                all_ocr.append(f_ocr)
            scene.append(
                {
                    "timestamp_seconds": int(ts),
                    "timestamp": int(ts),
                    "label": f"Сцена {n + 1} · {int(ts)}с",
                    "text": f_ocr[:200],
                    "ocr": f_ocr[:200],
                    "objects": f_objs,
                    "image": thumb,
                    "flagged": bool(f_objs),
                }
            )

        ocr_text = "\n".join(all_ocr).strip()
        if qr:
            ocr_text = (ocr_text + "\n" + "\n".join(sorted(qr))).strip()

        base.update(
            {
                "mode": "real" if (frames or transcript) else "fallback",
                "transcript": transcript,
                "ocr_text": ocr_text,
                "objects": sorted(objects),
                "brands": sorted(brands),
                "qr_links": sorted(qr),
                "is_fake_payout": fake_payout,
                "scene_timeline": scene,
                "audio_markers": audio_markers[:40],
                "frames_analyzed": len(frames),
                "visual_fraud": bool(objects or brands or fake_payout),
            }
        )
        return base
    except Exception as exc:  # noqa: BLE001
        logger.warning("analyze_video failed: %s", exc)
        return base
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except Exception:  # noqa: BLE001
                pass

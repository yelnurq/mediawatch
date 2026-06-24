"""Video listing + on-demand re-analysis (enqueues a Celery job)."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, ActivityEvent, Case, Video
from app.security.auth import require_role

logger = logging.getLogger("amw.videos")
router = APIRouter(tags=["videos"])


@router.get("/videos")
def list_videos(db: Session = Depends(get_db), page: int = 1, page_size: int = 30):
    total = db.query(Video).count()
    rows = (
        db.query(Video).order_by(Video.publish_date.desc())
        .offset((page - 1) * page_size).limit(page_size).all()
    )
    items = []
    for v in rows:
        case = db.query(Case).filter(Case.video_id == v.id).one_or_none()
        acc = db.get(Account, v.account_id)
        items.append(
            {
                "id": v.id, "title": v.title, "platform": v.platform, "views": v.views,
                "publish_date": v.publish_date.isoformat(), "thumbnail_color": v.thumbnail_color,
                "duration_seconds": v.duration_seconds, "analysis_status": v.analysis_status,
                "author": acc.username if acc else "",
                "case_id": case.id if case else None,
                "risk_score": case.risk_score if case else None,
            }
        )
    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.post("/videos/{video_id}/reanalyze")
def reanalyze(
    video_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    video = db.get(Video, video_id)
    if video is None:
        raise HTTPException(404, "Video not found")
    try:
        from app.tasks import analyze_video

        task = analyze_video.delay(video_id)
        return {"status": "queued", "task_id": task.id, "video_id": video_id}
    except Exception as exc:  # noqa: BLE001 — broker may be unavailable in dev
        return {"status": "enqueue_failed", "detail": str(exc), "video_id": video_id}


@router.post("/videos/{video_id}/analyze-media")
def analyze_media(
    video_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    """Скачивает медиафайл собранного видео по его URL и прогоняет через тот же
    покадровый видео-конвейер (кадры + аудио ASR + Vision/OCR/QR), обновляя кейс
    реальными сценами/объектами/риском. Ключи не нужны; всегда HTTP 200."""
    video = db.get(Video, video_id)
    if video is None:
        raise HTTPException(404, "Video not found")
    case = db.query(Case).filter(Case.video_id == video_id).one_or_none()
    if case is None:
        return {"status": "error", "reason": "у видео нет связанного кейса"}

    try:
        from app.providers import media_fetch, video as video_provider

        if not video_provider.available():
            return {"status": "disabled", "reason": "видео-конвейер недоступен (нет opencv/ffmpeg)"}
        if not media_fetch.is_fetchable(video.url):
            return {"status": "skipped",
                    "reason": "у видео нет внешнего URL для скачивания (ручной ввод/загрузка)"}
        if not media_fetch.available():
            return {"status": "disabled",
                    "reason": "yt-dlp недоступен — установите зависимость для скачивания"}

        data = media_fetch.download(video.url)
        if not data:
            return {"status": "fetch_failed",
                    "reason": "не удалось скачать медиа (площадка могла заблокировать дата-центровый IP, "
                              "ролик длиннее лимита или недоступен)"}

        vres = video_provider.analyze_video(data, filename=f"{video_id}.mp4")
        from app.video_apply import apply_video_analysis

        out = apply_video_analysis(db, video, case, vres)
        db.commit()
        return {"video_id": video_id, "case_id": case.id, "bytes_downloaded": len(data), **out}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("analyze-media failed")
        return {"status": "error", "reason": str(exc)[:200], "video_id": video_id}


@router.post("/videos/{video_id}/collect-comments")
def collect_comments(
    video_id: str,
    max_results: int = 50,
    db: Session = Depends(get_db),
    user: dict = Depends(require_role("analyst")),
):
    """§2/§4/§8 — собирает комментарии ролика (YouTube), сохраняет их, извлекает
    сущности из текста комментариев (Telegram/кошельки/ссылки, которые часто
    дропают в комментах) и выделяет самых активных комментаторов-участников."""
    import re
    from collections import Counter

    from app.models import Comment

    video = db.get(Video, video_id)
    if video is None:
        raise HTTPException(404, "Video not found")
    case = db.query(Case).filter(Case.video_id == video_id).one_or_none()
    if case is None:
        return {"status": "error", "reason": "у видео нет связанного кейса"}
    if (video.platform or "").lower() != "youtube":
        return {"status": "disabled",
                "reason": f"Сбор комментариев для «{video.platform}» требует ключей/куки площадки"}

    m = re.search(r"(?:v=|youtu\.be/|/shorts/)([A-Za-z0-9_-]{6,})", video.url or "")
    if not m:
        return {"status": "skipped", "reason": "не удалось определить внешний id YouTube-видео"}
    ext_id = m.group(1)

    try:
        from app.collectors import youtube as yt

        res = yt.fetch_comments(ext_id, max_results=max_results)
    except Exception as exc:  # noqa: BLE001
        logger.warning("collect-comments fetch failed: %s", exc)
        return {"status": "error", "reason": str(exc)[:160]}

    if res.get("mode") != "real":
        return {"status": res.get("mode", "fallback"),
                "reason": res.get("reason", "комментарии недоступны (возможно отключены)")}

    comments = res.get("comments") or []
    if not comments:
        return {"status": "ok", "stored": 0, "participants": [], "entities_from_comments": 0,
                "note": "комментарии отсутствуют"}

    # Сохраняем комментарии (с пометкой источника в авторе).
    stored = 0
    for c in comments[:max_results]:
        body = (c.get("text") or "").strip()
        if not body:
            continue
        db.add(Comment(case_id=case.id, author=(c.get("author") or "viewer")[:120], body=body[:2000]))
        stored += 1

    # §4/§7 — сущности, которые скамеры дропают в комментариях (Telegram/кошельки/домены).
    ent_count = 0
    try:
        from app.providers import ner

        joined = "\n".join((c.get("text") or "") for c in comments)[:8000]
        ents = ner.extract_entities(joined)
        if ents:
            r = ner.create_relationships(db, case.id, ents)
            ent_count = r.get("created", 0) + r.get("linked", 0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("collect-comments NER failed: %s", exc)

    # §8 — самые активные / часто повторяющиеся комментаторы.
    counter = Counter((c.get("author") or "viewer") for c in comments)
    participants = [{"author": a, "count": n} for a, n in counter.most_common(10)]

    db.add(ActivityEvent(
        kind="system", actor="comments", case_id=case.id,
        message=f"Собрано {stored} комментариев, участников {len(counter)}, сущностей из комментариев {ent_count}",
        meta={},
    ))
    db.commit()
    return {
        "status": "ok", "video_id": video_id, "case_id": case.id,
        "stored": stored, "unique_commenters": len(counter),
        "participants": participants, "entities_from_comments": ent_count,
    }

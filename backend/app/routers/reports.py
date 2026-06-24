"""Генератор отчётов — экспорт расследования в PDF (на русском языке)."""
from __future__ import annotations

import io
import logging
import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy.orm import Session

from app.database import get_db
from app.graph_builder import build_graph
from app.models import Account, Case, CaseEntity, Entity, Video

logger = logging.getLogger("amw.reports")
router = APIRouter(tags=["reports"])

DARK = colors.HexColor("#0b1220")
CARD = colors.HexColor("#111827")
ACCENT = colors.HexColor("#38bdf8")
DANGER = colors.HexColor("#ef4444")
MUTED = colors.HexColor("#64748b")

CATEGORY_RU = {
    "Investment Fraud": "Инвестиционное мошенничество",
    "Pyramid Scheme": "Финансовая пирамида",
    "Illegal Gambling": "Нелегальный гэмблинг",
    "Crypto Scam": "Криптомошенничество",
    "Giveaway Scam": "Мошеннические розыгрыши",
}
SEVERITY_RU = {"critical": "Критический", "high": "Высокий", "medium": "Средний", "low": "Низкий"}
STATUS_RU = {"open": "Открыт", "in_review": "На проверке", "escalated": "Эскалирован", "closed": "Закрыт"}
ENTITY_RU = {"telegram": "Telegram", "website": "Сайт", "wallet": "Кошелёк", "phone": "Телефон", "email": "Email"}

# ---- Cyrillic-capable font (DejaVu); falls back to Helvetica if absent ----
_FONT, _FONT_BOLD = "Helvetica", "Helvetica-Bold"
try:
    _base = "/usr/share/fonts/truetype/dejavu"
    if os.path.exists(f"{_base}/DejaVuSans.ttf"):
        pdfmetrics.registerFont(TTFont("AMW", f"{_base}/DejaVuSans.ttf"))
        pdfmetrics.registerFont(TTFont("AMW-Bold", f"{_base}/DejaVuSans-Bold.ttf"))
        _FONT, _FONT_BOLD = "AMW", "AMW-Bold"
except Exception as exc:  # noqa: BLE001
    logger.warning("Cyrillic font not registered, using Helvetica: %s", exc)


def _cat(v: str) -> str:
    return CATEGORY_RU.get(v, v)


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("AMWTitle", parent=ss["Title"], fontName=_FONT_BOLD, textColor=colors.white, fontSize=20))
    ss.add(ParagraphStyle("AMWH2", parent=ss["Heading2"], fontName=_FONT_BOLD, textColor=ACCENT, fontSize=13, spaceBefore=12))
    ss.add(ParagraphStyle("AMWBody", parent=ss["BodyText"], fontName=_FONT, textColor=colors.HexColor("#cbd5e1"), fontSize=9.5, leading=14, alignment=TA_LEFT))
    ss.add(ParagraphStyle("AMWMuted", parent=ss["BodyText"], fontName=_FONT, textColor=MUTED, fontSize=8))
    return ss


def _ru_summary(case: Case, video: Video | None, entities: list[Entity]) -> str:
    ent_types = sorted({ENTITY_RU.get(e.type, e.type) for e in entities})
    ent_str = ", ".join(ent_types) if ent_types else "прямые контактные сущности не обнаружены"
    views = video.views if video else 0
    return (
        f"Кейс {case.id} классифицирован как «{_cat(case.category)}» с уровнем риска "
        f"{case.risk_score}/100 (серьёзность: {SEVERITY_RU.get(case.severity, case.severity)}). "
        f"Контент демонстрирует признаки финансового мошенничества и направляет аудиторию в "
        f"сторонние каналы для завершения схемы. Извлечённые сущности: {ent_str}. "
        f"Оценочный охват аудитории — {views:,} просмотров, что определяет потенциальный ущерб."
    )


def _ai_conclusion(case: Case, summary_ru: str) -> str:
    """AI-вывод на русском: OpenAI при наличии ключа, иначе детерминированный текст."""
    try:
        from app.providers import openai_llm

        if openai_llm.available():
            sys = (
                "Ты — старший аналитик финансовой разведки. Сформируй краткий профессиональный "
                "вывод по делу на русском языке (не более 6 предложений). Опирайся только на данные."
            )
            usr = (
                f"Категория: {_cat(case.category)}. Риск: {case.risk_score}/100. "
                f"Серьёзность: {SEVERITY_RU.get(case.severity, case.severity)}. "
                f"Сводка: {summary_ru} Рекомендации: {'; '.join(case.recommendations or [])}."
            )
            r = openai_llm.chat(sys, usr, max_tokens=400)
            if r.get("mode") == "real" and r.get("text"):
                return r["text"]
    except Exception as exc:  # noqa: BLE001
        logger.warning("AI conclusion fallback: %s", exc)
    return (
        f"Совокупность сигналов речевого, текстового и сетевого каналов указывает на организованную "
        f"схему категории «{_cat(case.category)}». Рекомендуется приоритетная проверка и блокировка "
        f"связанных off-platform каналов. Уровень риска: {case.risk_score}/100."
    )


def build_report_pdf(case_id: str, db: Session) -> io.BytesIO:
    """Строит PDF-отчёт по кейсу и возвращает BytesIO (для переиспользования).

    Используется как маршрутом /reports/{id}.pdf, так и экспортом bundle.zip.
    Бросает HTTPException(404), если кейс не найден.
    """
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Кейс не найден")
    video = db.get(Video, case.video_id)
    account = db.get(Account, video.account_id) if video else None
    entities = (
        db.query(Entity)
        .join(CaseEntity, CaseEntity.entity_id == Entity.id)
        .filter(CaseEntity.case_id == case_id)
        .all()
    )
    nodes, edges = build_graph(limit=1, db=db, case_id=case_id)
    summary_ru = _ru_summary(case, video, entities)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, topMargin=18 * mm, bottomMargin=18 * mm,
        leftMargin=16 * mm, rightMargin=16 * mm, title=f"Отчёт {case_id}",
    )
    ss = _styles()
    flow = []

    def banner(canvas, _doc):
        canvas.saveState()
        canvas.setFillColor(DARK)
        canvas.rect(0, 0, A4[0], A4[1], fill=1, stroke=0)
        canvas.setFillColor(CARD)
        canvas.rect(0, A4[1] - 30 * mm, A4[0], 30 * mm, fill=1, stroke=0)
        canvas.setFillColor(ACCENT)
        canvas.setFont(_FONT_BOLD, 14)
        canvas.drawString(16 * mm, A4[1] - 16 * mm, "AI MEDIA WATCH")
        canvas.setFillColor(MUTED)
        canvas.setFont(_FONT, 8)
        canvas.drawString(16 * mm, A4[1] - 22 * mm, "Финансовая разведка — КОНФИДЕНЦИАЛЬНО")
        canvas.drawRightString(A4[0] - 16 * mm, 12 * mm, f"Кейс {case_id}")
        canvas.restoreState()

    flow.append(Spacer(1, 14 * mm))
    flow.append(Paragraph(f"Отчёт о расследовании — {case_id}", ss["AMWTitle"]))
    flow.append(Paragraph(
        f"{_cat(case.category)} &nbsp;•&nbsp; Серьёзность: {SEVERITY_RU.get(case.severity, case.severity)} "
        f"&nbsp;•&nbsp; Риск: {case.risk_score}/100 &nbsp;•&nbsp; Уверенность: {case.confidence}%",
        ss["AMWMuted"]))
    flow.append(Spacer(1, 4))
    flow.append(HRFlowable(width="100%", color=colors.HexColor("#1f2937")))

    flow.append(Paragraph("Краткая сводка", ss["AMWH2"]))
    flow.append(Paragraph(summary_ru, ss["AMWBody"]))

    flow.append(Paragraph("Факты по кейсу", ss["AMWH2"]))
    facts = [
        ["Платформа", video.platform if video else "-", "Автор", account.username if account else "-"],
        ["Просмотры", f"{video.views:,}" if video else "-", "Подписчики", f"{account.followers:,}" if account else "-"],
        ["Опубликовано", video.publish_date.strftime("%d.%m.%Y") if video else "-", "Приоритет", case.priority],
        ["Геолокация", f"{case.city}, {case.country}", "Статус", STATUS_RU.get(case.status, case.status)],
    ]
    t = Table(facts, colWidths=[28 * mm, 56 * mm, 28 * mm, 56 * mm])
    t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), _FONT),
        ("BACKGROUND", (0, 0), (-1, -1), CARD),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#cbd5e1")),
        ("TEXTCOLOR", (0, 0), (0, -1), ACCENT),
        ("TEXTCOLOR", (2, 0), (2, -1), ACCENT),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#1f2937")),
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [CARD, colors.HexColor("#0f172a")]),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    flow.append(t)

    flow.append(Paragraph("Оценка риска", ss["AMWH2"]))
    rb = [["Канал", "Оценка"],
          ["Речь", case.risk_speech], ["Текст (OCR)", case.risk_ocr], ["Видео", case.risk_visual],
          ["Метаданные", case.risk_metadata], ["Сеть", case.risk_network]]
    rt = Table(rb, colWidths=[60 * mm, 30 * mm])
    rt.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), _FONT),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
        ("BACKGROUND", (0, 1), (-1, -1), CARD),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#cbd5e1")),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#1f2937")),
        ("PADDING", (0, 0), (-1, -1), 4),
    ]))
    flow.append(rt)

    flow.append(Paragraph("Доказательства — хронология", ss["AMWH2"]))
    for item in (case.timeline or [])[:8]:
        flag = " ⚠" if item.get("flagged") else ""
        flow.append(Paragraph(f"<b>{item.get('label','')}</b>  {item.get('text','')}{flag}", ss["AMWBody"]))

    flow.append(Paragraph("Текст на экране (OCR)", ss["AMWH2"]))
    ocr_txt = " | ".join(f"{o.get('text')} ({int(o.get('confidence',0)*100)}%)" for o in (case.ocr_evidence or []))
    flow.append(Paragraph(ocr_txt or "Не обнаружено", ss["AMWBody"]))

    flow.append(Paragraph("Обнаруженные объекты", ss["AMWH2"]))
    obj_txt = ", ".join(o.get("label") for o in (case.detected_objects or []))
    flow.append(Paragraph(obj_txt or "Не обнаружено", ss["AMWBody"]))

    flow.append(Paragraph("Связанные сущности", ss["AMWH2"]))
    if entities:
        erows = [["Тип", "Значение", "Риск"]] + [[ENTITY_RU.get(e.type, e.type), e.value, e.risk] for e in entities]
        et = Table(erows, colWidths=[28 * mm, 110 * mm, 20 * mm])
        et.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), _FONT),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
            ("BACKGROUND", (0, 1), (-1, -1), CARD),
            ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#cbd5e1")),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#1f2937")),
            ("PADDING", (0, 0), (-1, -1), 4),
        ]))
        flow.append(et)
    else:
        flow.append(Paragraph("Сущности не извлечены.", ss["AMWBody"]))

    flow.append(Paragraph("Граф связей", ss["AMWH2"]))
    flow.append(Paragraph(
        f"{len(nodes)} узлов / {len(edges)} связей. "
        + "; ".join(f"{e.source.split(':')[0]} —{e.label}→ {e.target.split(':')[0]}" for e in edges[:8]),
        ss["AMWBody"]))

    flow.append(Paragraph("Рекомендации", ss["AMWH2"]))
    for r in (case.recommendations or []):
        flow.append(Paragraph(f"• {r}", ss["AMWBody"]))

    flow.append(Paragraph("Вывод ИИ", ss["AMWH2"]))
    flow.append(Paragraph(_ai_conclusion(case, summary_ru), ss["AMWBody"]))

    flow.append(Spacer(1, 6 * mm))
    flow.append(Paragraph(
        "Сформировано платформой AI Media Watch. Документ содержит машинно-сгенерированные "
        "разведданные и требует верификации аналитиком перед принятием мер.", ss["AMWMuted"]))

    doc.build(flow, onFirstPage=banner, onLaterPages=banner)
    buf.seek(0)
    return buf


@router.get("/reports/{case_id}.pdf")
def case_report(case_id: str, db: Session = Depends(get_db)):
    buf = build_report_pdf(case_id, db)
    return StreamingResponse(
        buf, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{case_id}-otchet.pdf"'},
    )

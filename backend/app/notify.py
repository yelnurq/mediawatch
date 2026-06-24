"""Каналы уведомлений (additive).

Лёгкие, ленивые отправители оповещений. Каждый канал:
  * читает конфигурацию из ``app.config.settings``;
  * подключает тяжёлые/сетевые зависимости только при вызове;
  * НИКОГДА не бросает исключение наружу — всегда возвращает
    ``{"ok": bool, "detail": str}``.

``notify_all`` рассылает сообщение во все настроенные каналы и возвращает
список результатов по каждому каналу.

Все пользовательские строки на русском языке.
"""
from __future__ import annotations

import logging
from typing import Any

from app.config import settings

logger = logging.getLogger("amw.notify")


# ---------------------------------------------------------------------------
# Признаки настроенности каналов
# ---------------------------------------------------------------------------
def telegram_configured() -> bool:
    return bool(settings.telegram_bot_token and settings.telegram_chat_id)


def email_configured() -> bool:
    return bool(settings.smtp_host and settings.smtp_from)


def webhook_configured() -> bool:
    return bool(settings.alert_webhook_url)


def channel_status() -> dict[str, bool]:
    """Какие каналы настроены."""
    return {
        "telegram": telegram_configured(),
        "email": email_configured(),
        "webhook": webhook_configured(),
    }


# ---------------------------------------------------------------------------
# Telegram (через httpx Bot API)
# ---------------------------------------------------------------------------
def send_telegram(text: str) -> dict[str, Any]:
    """Отправить сообщение в Telegram через Bot API."""
    if not telegram_configured():
        return {"ok": False, "detail": "Telegram не настроен (нет токена или chat_id)"}
    try:
        import httpx  # ленивый импорт

        url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
        payload = {
            "chat_id": settings.telegram_chat_id,
            "text": text[:4000],
            "disable_web_page_preview": True,
        }
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, json=payload)
        if resp.status_code == 200 and resp.json().get("ok"):
            return {"ok": True, "detail": "Сообщение отправлено в Telegram"}
        return {
            "ok": False,
            "detail": f"Telegram API вернул код {resp.status_code}: {resp.text[:200]}",
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("send_telegram failed: %s", exc)
        return {"ok": False, "detail": f"Ошибка Telegram: {str(exc)[:200]}"}


# ---------------------------------------------------------------------------
# Email (через стандартную библиотеку smtplib)
# ---------------------------------------------------------------------------
def send_email(subject: str, text: str) -> dict[str, Any]:
    """Отправить письмо по SMTP. Получатель — smtp_user (или smtp_from)."""
    if not email_configured():
        return {"ok": False, "detail": "Email не настроен (нет SMTP-хоста)"}
    try:
        import smtplib  # ленивый импорт
        from email.message import EmailMessage

        recipient = settings.smtp_user or settings.smtp_from
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = settings.smtp_from
        msg["To"] = recipient
        msg.set_content(text)

        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            try:
                smtp.starttls()
            except Exception:  # noqa: BLE001 — сервер может не поддерживать TLS
                pass
            if settings.smtp_user and settings.smtp_password:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        return {"ok": True, "detail": f"Письмо отправлено на {recipient}"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("send_email failed: %s", exc)
        return {"ok": False, "detail": f"Ошибка Email: {str(exc)[:200]}"}


# ---------------------------------------------------------------------------
# Webhook (через httpx)
# ---------------------------------------------------------------------------
def send_webhook(payload: dict[str, Any]) -> dict[str, Any]:
    """Отправить произвольный JSON-payload на настроенный webhook."""
    if not webhook_configured():
        return {"ok": False, "detail": "Webhook не настроен (нет alert_webhook_url)"}
    try:
        import httpx  # ленивый импорт

        with httpx.Client(timeout=10.0) as client:
            resp = client.post(settings.alert_webhook_url, json=payload)
        if 200 <= resp.status_code < 300:
            return {"ok": True, "detail": f"Webhook доставлен (код {resp.status_code})"}
        return {
            "ok": False,
            "detail": f"Webhook вернул код {resp.status_code}: {resp.text[:200]}",
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("send_webhook failed: %s", exc)
        return {"ok": False, "detail": f"Ошибка Webhook: {str(exc)[:200]}"}


# ---------------------------------------------------------------------------
# Рассылка во все каналы
# ---------------------------------------------------------------------------
def notify_all(
    subject: str, text: str, meta: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Разослать оповещение во все настроенные каналы.

    Возвращает список результатов вида
    ``{"channel": str, "ok": bool, "detail": str}``.
    Никогда не бросает исключений.
    """
    meta = meta or {}
    results: list[dict[str, Any]] = []

    body = f"{subject}\n\n{text}" if subject else text

    if telegram_configured():
        r = send_telegram(body)
        results.append({"channel": "telegram", **r})

    if email_configured():
        r = send_email(subject or "AI Media Watch", text)
        results.append({"channel": "email", **r})

    if webhook_configured():
        payload = {"subject": subject, "text": text, "meta": meta}
        r = send_webhook(payload)
        results.append({"channel": "webhook", **r})

    if not results:
        results.append(
            {
                "channel": "none",
                "ok": False,
                "detail": "Ни один канал уведомлений не настроен",
            }
        )
    return results

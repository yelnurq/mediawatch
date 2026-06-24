"""One-time interactive Telethon login → prints a Telethon StringSession.

Run it inside the backend container (it has telethon installed and receives the
TELEGRAM_API_ID / TELEGRAM_API_HASH env vars):

    docker compose exec backend python -m scripts.telethon_login

You will be prompted for:
  * the phone number of the Telegram account (e.g. +7700...),
  * the login code Telegram sends to that account,
  * the 2FA password, if the account has one enabled.

On success it prints a TELEGRAM_SESSION string. Paste it into .env:

    TELEGRAM_SESSION=<that string>

then rebuild + restart so both services pick it up:

    docker compose up -d --build backend worker

The session authorises the collector to read channels the account can see.
Keep it secret — it grants full access to that Telegram account.
"""
from __future__ import annotations

import asyncio
import os


async def main() -> None:
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    api_id = os.getenv("TELEGRAM_API_ID")
    api_hash = os.getenv("TELEGRAM_API_HASH")
    if not api_id or not api_hash:
        raise SystemExit(
            "TELEGRAM_API_ID / TELEGRAM_API_HASH are not set in the environment. "
            "Set them in .env and run inside the backend container."
        )

    try:
        api_id_int = int(api_id)
    except ValueError:
        raise SystemExit("TELEGRAM_API_ID must be an integer")

    client = TelegramClient(StringSession(), api_id_int, api_hash)
    # Interactive: prompts for phone + login code (+ 2FA password if enabled).
    await client.start()

    me = await client.get_me()
    session = client.session.save()

    print("\n================ TELEGRAM_SESSION ================")
    print(session)
    print("==================================================")
    print(f"Authorized as: {getattr(me, 'username', None) or me.phone}")
    print("Paste the line above into .env as:  TELEGRAM_SESSION=<that string>")
    print("Then:  docker compose up -d --build backend worker")

    await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())

"""One-time login of the helper account.

Interactive (prints HELPER_SESSION for .env):
    docker compose run --rm -it worker python -m app.helper_login

Two-step, no TTY needed (state + resulting session are written to HELPER_STATE, never printed):
    ... python -m app.helper_login send +998901234567
    ... python -m app.helper_login code 12345 [2fa-password]
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession

from app.config import settings

STATE = Path(os.environ.get("HELPER_STATE", "/state/helper.json"))


def _client(session: str = "") -> TelegramClient:
    if not (settings.tg_api_id and settings.tg_api_hash):
        raise SystemExit("TG_API_ID / TG_API_HASH .env da yo'q (https://my.telegram.org → API development tools)")
    return TelegramClient(StringSession(session), settings.tg_api_id, settings.tg_api_hash)


def _save(data: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(data))
    STATE.chmod(0o600)


async def interactive() -> None:
    client = _client()
    await client.start()  # asks phone, code, 2FA password
    me = await client.get_me()
    print(f"\nKirildi: {me.first_name} (@{me.username}, id={me.id})")
    print("\n.env ga qo'shing (MAXFIY — hech kimga bermang):\n")
    print(f"HELPER_SESSION={client.session.save()}\n")
    await client.disconnect()


async def send(phone: str) -> None:
    client = _client()
    await client.connect()
    sent = await client.send_code_request(phone)
    _save({"phone": phone, "hash": sent.phone_code_hash, "session": client.session.save()})
    await client.disconnect()
    print("Kod yuborildi (Telegram ilovasiga keladi).")


async def code(value: str, password: str | None) -> None:
    st = json.loads(STATE.read_text())
    client = _client(st["session"])
    await client.connect()
    try:
        await client.sign_in(st["phone"], value, phone_code_hash=st["hash"])
    except SessionPasswordNeededError:
        if not password:
            _save({**st, "session": client.session.save()})
            await client.disconnect()
            raise SystemExit("2FA parol kerak: ... code <kod> <parol>")
        await client.sign_in(password=password)
    me = await client.get_me()
    _save({"result": client.session.save(), "me": {"id": me.id, "username": me.username}})
    await client.disconnect()
    print(f"Kirildi: {me.first_name} (@{me.username}, id={me.id})")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        asyncio.run(interactive())
    elif args[0] == "send" and len(args) == 2:
        asyncio.run(send(args[1]))
    elif args[0] == "code" and len(args) in (2, 3):
        asyncio.run(code(args[1], args[2] if len(args) == 3 else None))
    else:
        raise SystemExit(__doc__)

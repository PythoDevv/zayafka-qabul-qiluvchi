from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, time as dtime
from typing import Annotated, Any
from urllib.parse import parse_qsl
from zoneinfo import ZoneInfo

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app import services as svc
from app.config import settings
from app.db import get_session
from app.models import User

Session = Annotated[AsyncSession, Depends(get_session)]


def validate_init_data(init_data: str) -> dict[str, Any]:
    """Telegram Mini App initData HMAC check (core.telegram.org/bots/webapps)."""
    try:
        parsed = dict(parse_qsl(init_data, strict_parsing=True, keep_blank_values=True))
    except ValueError as exc:
        raise HTTPException(401, "bad initData") from exc
    received = parsed.pop("hash", "")
    check = "\n".join(f"{k}={parsed[k]}" for k in sorted(parsed))
    secret = hmac.new(b"WebAppData", settings.bot_token.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not received or not hmac.compare_digest(calc, received):
        raise HTTPException(401, "initData signature mismatch")
    if time.time() - int(parsed.get("auth_date", 0) or 0) > settings.auth_max_age:
        raise HTTPException(401, "initData expired — reopen the app")
    try:
        return json.loads(parsed["user"])
    except (KeyError, json.JSONDecodeError) as exc:
        raise HTTPException(401, "initData has no user") from exc


async def current_user(
    session: Session,
    x_init_data: Annotated[str, Header()] = "",
) -> User:
    if x_init_data:
        u = validate_init_data(x_init_data)
    elif settings.env == "dev" and settings.dev_auth_user_id:
        u = {"id": settings.dev_auth_user_id, "first_name": "Dev"}
    else:
        raise HTTPException(401, "Open the app from Telegram")
    user = await session.get(User, u["id"])
    if user is None or (datetime.now(user.last_seen_at.tzinfo) - user.last_seen_at).total_seconds() > 600:
        user, _ = await svc.upsert_user(
            session, u["id"], u.get("first_name", ""), u.get("last_name"), u.get("username"),
            u.get("language_code"), u.get("photo_url"),
        )
    if user.is_blocked:
        raise HTTPException(403, "blocked")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def admin_user(user: CurrentUser) -> User:
    if not svc.is_admin(user):
        raise HTTPException(403, "admins only")
    return user


async def super_user(user: CurrentUser) -> User:
    if not svc.is_super(user):
        raise HTTPException(403, "faqat katta admin")
    return user


AdminUser = Annotated[User, Depends(admin_user)]
SuperUser = Annotated[User, Depends(super_user)]


def app_state(request: Request) -> Any:
    return request.app.state


def today_start() -> datetime:
    tz = ZoneInfo(settings.timezone)
    return datetime.combine(datetime.now(tz).date(), dtime.min, tzinfo=tz)

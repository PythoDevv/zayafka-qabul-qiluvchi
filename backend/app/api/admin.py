"""Admin endpoints. Admins (role=admin): stats, users, ban, channels, broadcasts.
Super admins (ADMIN_IDS): additionally limits, settings and the admin list."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from aiogram.exceptions import TelegramAPIError
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import Date, cast, func, or_, select, update
from sqlalchemy.orm import aliased

from app import services as svc
from app.api.deps import AdminUser, Session, SuperUser, today_start
from app.config import settings
from app.models import Broadcast, Channel, JoinRequest, LimitTx, User

router = APIRouter(prefix="/admin")


@router.get("/stats")
async def stats(_: AdminUser, session: Session) -> dict[str, Any]:
    t0 = today_start()
    one = lambda q: session.scalar(q)  # noqa: E731
    approved_today = await one(select(func.coalesce(func.sum(-LimitTx.delta), 0))
                               .where(LimitTx.reason == "approve", LimitTx.created_at >= t0))
    day = cast(func.timezone(settings.timezone, LimitTx.created_at), Date)
    series = (await session.execute(
        select(day.label("d"), func.sum(-LimitTx.delta))
        .where(LimitTx.reason == "approve", LimitTx.created_at >= t0 - timedelta(days=13))
        .group_by("d").order_by("d")
    )).all()
    conf = await svc.get_settings(session)
    return {
        "users": await one(select(func.count()).select_from(User)),
        "users_today": await one(select(func.count()).select_from(User).where(User.created_at >= t0)),
        "users_blocked_bot": await one(select(func.count()).select_from(User).where(User.bot_blocked)),
        "channels": await one(select(func.count()).select_from(Channel).where(Channel.owner_id.is_not(None))),
        "channels_active": await one(select(func.count()).select_from(Channel)
                                     .where(Channel.owner_id.is_not(None), Channel.bot_is_admin)),
        "channels_helper": await one(select(func.count()).select_from(Channel).where(Channel.helper_is_admin)),
        "pending": await one(select(func.count()).select_from(JoinRequest).where(JoinRequest.status == "pending")),
        "approved_total": int(await one(select(func.coalesce(func.sum(Channel.approved_count), 0))) or 0),
        "approved_today": int(approved_today or 0),
        "referrals": await one(select(func.count()).select_from(User).where(User.referral_paid)),
        "series": [{"date": d.isoformat(), "approved": int(n)} for d, n in series],
        "top_channels": [{"id": c.id, "title": c.title, "username": c.username, "approved": c.approved_count}
                         for c in await session.scalars(select(Channel).where(Channel.owner_id.is_not(None))
                                                        .order_by(Channel.approved_count.desc()).limit(10))],
        "helper": conf.get("helper_account"),
        "helper_configured": settings.helper_enabled,
    }


@router.get("/users")
async def users(_: AdminUser, session: Session, q: str = "", offset: int = 0) -> list[dict]:
    stmt = select(User)
    q = q.strip().lstrip("@")
    if q:
        cond = or_(User.first_name.ilike(f"%{q}%"), User.username.ilike(f"%{q}%"))
        if q.isdigit():
            cond = or_(cond, User.id == int(q))
        stmt = stmt.where(cond)
    rows = list(await session.scalars(stmt.order_by(User.created_at.desc()).offset(offset).limit(50)))
    ids = [u.id for u in rows]
    ch = dict((await session.execute(select(Channel.owner_id, func.count()).where(Channel.owner_id.in_(ids))
                                     .group_by(Channel.owner_id))).all()) if ids else {}
    ref = dict((await session.execute(select(User.referred_by, func.count())
                                      .where(User.referred_by.in_(ids), User.referral_paid)
                                      .group_by(User.referred_by))).all()) if ids else {}
    return [{"id": u.id, "first_name": u.first_name, "last_name": u.last_name, "username": u.username,
             "limit": u.limit_balance, "approved_total": u.approved_total, "channels": ch.get(u.id, 0),
             "referrals": ref.get(u.id, 0), "is_blocked": u.is_blocked, "bot_blocked": u.bot_blocked,
             "role": "super" if svc.is_super(u) else u.role,
             "created_at": u.created_at} for u in rows]


class LimitBody(BaseModel):
    delta: int = Field(ge=-100_000_000, le=100_000_000)
    note: str | None = Field(default=None, max_length=200)


@router.post("/users/{user_id}/limit")
async def change_limit(user_id: int, body: LimitBody, admin_: SuperUser, session: Session) -> dict:
    if await session.get(User, user_id) is None:
        raise HTTPException(404, "user not found")
    await svc.credit(session, user_id, body.delta, "admin", note=body.note or f"admin {admin_.id}")
    await session.commit()
    return {"limit": await session.scalar(select(User.limit_balance).where(User.id == user_id))}


class BlockBody(BaseModel):
    blocked: bool


@router.post("/users/{user_id}/block")
async def block(user_id: int, body: BlockBody, admin_: AdminUser, session: Session) -> dict:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(404, "user not found")
    if svc.is_super(user) or (svc.is_admin(user) and not svc.is_super(admin_)):
        raise HTTPException(403, "adminni bloklab bo'lmaydi")
    user.is_blocked = body.blocked
    await session.commit()
    return {"ok": True}


@router.get("/channels")
async def channels(_: AdminUser, session: Session, q: str = "", offset: int = 0) -> list[dict]:
    owner = aliased(User)
    stmt = select(Channel, owner).outerjoin(owner, owner.id == Channel.owner_id)
    q = q.strip().lstrip("@")
    if q:
        stmt = stmt.where(or_(Channel.title.ilike(f"%{q}%"), Channel.username.ilike(f"%{q}%")))
    rows = (await session.execute(stmt.order_by(Channel.added_at.desc()).offset(offset).limit(50))).all()
    counts = await svc.pending_counts(session, [c.id for c, _ in rows])
    return [{"id": c.id, "title": c.title, "username": c.username, "bot_is_admin": c.bot_is_admin,
             "bot_can_invite": c.bot_can_invite, "helper_is_admin": c.helper_is_admin,
             "auto_approve": c.auto_approve, "approve_budget": c.approve_budget,
             "approved_count": c.approved_count, "pending": counts.get(c.id, 0),
             "owner": {"id": o.id, "first_name": o.first_name, "username": o.username} if o else None,
             "added_at": c.added_at} for c, o in rows]


@router.get("/settings")
async def get_settings(_: SuperUser, session: Session) -> dict:
    conf = await svc.get_settings(session)
    return {k: conf[k] for k in svc.PUBLIC_KEYS}


class RequiredChannel(BaseModel):
    chat: str = Field(min_length=2, max_length=100)  # @username or -100… id
    url: str | None = Field(default=None, max_length=300)  # invite link for private channels


class SettingsBody(BaseModel):
    referral_reward: int | None = Field(default=None, ge=0, le=10_000_000)
    start_bonus: int | None = Field(default=None, ge=0, le=10_000_000)
    guide_url: str | None = Field(default=None, max_length=500)
    support_url: str | None = Field(default=None, max_length=500)
    required_channels: list[RequiredChannel] | None = None
    greet_enabled: bool | None = None
    greet_text: str | None = Field(default=None, min_length=1, max_length=3000)
    greet_button: str | None = Field(default=None, min_length=1, max_length=64)


@router.put("/settings")
async def put_settings(body: SettingsBody, _: SuperUser, session: Session, request: Request) -> dict:
    data = body.model_dump(exclude_none=True)
    if body.required_channels is not None:
        resolved = []
        for rc in body.required_channels:
            chat_ref: int | str = int(rc.chat) if rc.chat.lstrip("-").isdigit() else "@" + rc.chat.lstrip("@")
            try:
                chat = await request.app.state.bot.get_chat(chat_ref)
            except TelegramAPIError as exc:
                raise HTTPException(400, f"{rc.chat}: bot kanalni ko'rmayapti — botni u yerga admin qiling") from exc
            url = rc.url or (f"https://t.me/{chat.username}" if chat.username else chat.invite_link)
            if not url:
                raise HTTPException(400, f"{rc.chat}: yopiq kanal — taklif havolasini kiriting")
            resolved.append({"id": chat.id, "title": chat.title or "", "url": url,
                             "chat": "@" + chat.username if chat.username else str(chat.id)})
        data["required_channels"] = resolved
    for key, value in data.items():
        await svc.set_setting(session, key, value)
    await session.commit()
    return await get_settings(_, session)


class BroadcastBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


@router.post("/broadcasts")
async def create_broadcast(body: BroadcastBody, admin_: AdminUser, session: Session) -> dict:
    b = Broadcast(text=body.text, created_by=admin_.id)
    session.add(b)
    await session.commit()
    return {"id": b.id}


@router.get("/broadcasts")
async def list_broadcasts(_: AdminUser, session: Session) -> list[dict]:
    rows = await session.scalars(select(Broadcast).order_by(Broadcast.id.desc()).limit(20))
    return [{"id": b.id, "text": b.text, "is_post": b.message_id is not None, "status": b.status,
             "total": b.total, "sent": b.sent, "failed": b.failed, "created_at": b.created_at} for b in rows]


@router.post("/broadcasts/{bid}/stop")
async def stop_broadcast(bid: int, _: AdminUser, session: Session) -> dict:
    await session.execute(update(Broadcast).where(Broadcast.id == bid, Broadcast.status.in_(("pending", "running")))
                          .values(status="stopped", finished_at=func.now()))
    await session.commit()
    return {"ok": True}


# ── Bot admins (super admin only) ────────────────────────────────────────


@router.get("/admins")
async def list_admins(_: SuperUser, session: Session) -> list[dict]:
    rows = await session.scalars(select(User).where(or_(User.role == "admin", User.id.in_(settings.admin_id_set)))
                                 .order_by(User.created_at))
    found = {u.id: u for u in rows}
    out = [{"id": i, "first_name": found[i].first_name if i in found else "", "username":
            found[i].username if i in found else None, "super": True} for i in sorted(settings.admin_id_set)]
    out += [{"id": u.id, "first_name": u.first_name, "username": u.username, "super": False}
            for u in found.values() if not svc.is_super(u)]
    return out


class AdminAddBody(BaseModel):
    query: str = Field(min_length=1, max_length=64)  # Telegram ID or @username


@router.post("/admins")
async def add_admin(body: AdminAddBody, _: SuperUser, session: Session) -> dict:
    q = body.query.strip().lstrip("@")
    cond = User.id == int(q) if q.isdigit() else func.lower(User.username) == q.lower()
    user = await session.scalar(select(User).where(cond).limit(1))
    if user is None:
        raise HTTPException(404, "Foydalanuvchi topilmadi — u avval botga /start bosishi kerak")
    user.role, user.is_blocked = "admin", False
    await session.commit()
    return {"id": user.id, "first_name": user.first_name, "username": user.username}


@router.delete("/admins/{user_id}")
async def remove_admin(user_id: int, _: SuperUser, session: Session) -> dict:
    await session.execute(update(User).where(User.id == user_id).values(role="user"))
    await session.commit()
    return {"ok": True}

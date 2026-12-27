from __future__ import annotations

import json
import secrets
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any, Literal

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from fastapi import APIRouter, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy import Date, cast, delete, func, or_, select

from app import services as svc
from app.api import admin
from app.api.deps import CurrentUser, Session, today_start
from app.bot import notify_referral
from app.config import settings
from app.models import Channel, ChannelEvent, ChannelMember, ChannelStat, JoinRequest, LimitTx, User


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ANN201
    app.state.bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode="HTML"))
    app.state.redis = Redis.from_url(settings.redis_url)
    yield
    await app.state.bot.session.close()
    await app.state.redis.aclose()


app = FastAPI(title="Zayavka bot API", lifespan=lifespan, docs_url=None, redoc_url=None)
r = APIRouter(prefix="/api/v1")


@r.get("/health")
async def health() -> dict:
    return {"ok": True}


def bot_username(conf: dict) -> str:
    return (conf.get("bot_info") or {}).get("username") or ""


@r.get("/me")
async def me(user: CurrentUser, session: Session, request: Request) -> dict[str, Any]:
    conf = await svc.get_settings(session)
    st = request.app.state
    gate = await svc.unjoined_channels(st.bot, st.redis, user.id, conf["required_channels"])
    if not gate and user.referred_by and not user.referral_paid:
        paid = await svc.pay_referral(session, user.id)
        await notify_referral(st.bot, user, paid)
    ch_ids = await visible_channel_ids(session, user.id)
    pending = sum((await svc.pending_counts(session, ch_ids)).values())
    ref_count = await session.scalar(
        select(func.count()).select_from(User).where(User.referred_by == user.id, User.referral_paid)
    )
    bot = bot_username(conf)
    helper = conf.get("helper_account") or {}
    return {
        "user": {"id": user.id, "first_name": user.first_name, "last_name": user.last_name,
                 "username": user.username, "photo_url": user.photo_url, "lang": user.lang},
        "limit": user.limit_balance,
        "approved_total": user.approved_total,
        "channels": len(ch_ids),
        "pending": pending,
        "is_admin": svc.is_admin(user),
        "is_super": svc.is_super(user),
        "gate": [{"title": c.get("title"), "url": c.get("url")} for c in gate],
        "referral": {"link": f"https://t.me/{bot}?start=r{user.id}" if bot else "",
                     "count": ref_count or 0, "reward": conf["referral_reward"]},
        "conf": {
            "bot_username": bot,
            "helper_username": helper.get("username") or "",
            "guide_url": conf["guide_url"],
            "support_url": conf["support_url"],
            "add_channel_url": f"https://t.me/{bot}?startchannel&admin=invite_users" if bot else "",
            "add_group_url": f"https://t.me/{bot}?startgroup&admin=invite_users" if bot else "",
        },
    }


class MePatch(BaseModel):
    lang: Literal["uz", "ru", "en"]


@r.patch("/me")
async def patch_me(body: MePatch, user: CurrentUser, session: Session) -> dict:
    user.lang = body.lang
    await session.commit()
    return {"ok": True}


@r.get("/history")
async def history(user: CurrentUser, session: Session, offset: int = 0) -> list[dict]:
    rows = (await session.execute(
        select(LimitTx, Channel.title)
        .outerjoin(Channel, Channel.id == LimitTx.channel_id)
        .where(LimitTx.user_id == user.id)
        .order_by(LimitTx.id.desc()).offset(offset).limit(50)
    )).all()
    return [{"id": tx.id, "delta": tx.delta, "reason": tx.reason, "note": tx.note,
             "channel": title, "created_at": tx.created_at} for tx, title in rows]


@r.get("/referrals")
async def referrals(user: CurrentUser, session: Session) -> list[dict]:
    rows = await session.scalars(
        select(User).where(User.referred_by == user.id).order_by(User.created_at.desc()).limit(100)
    )
    return [{"first_name": u.first_name, "username": u.username, "paid": u.referral_paid,
             "created_at": u.created_at} for u in rows]


# ── Channels ─────────────────────────────────────────────────────────────
# Access: owner (everything), manager (approve controls), viewer (read-only).

MANAGE = ("owner", "manager")


async def visible_channel_ids(session: Session, user_id: int) -> list[int]:
    member = select(ChannelMember.channel_id).where(ChannelMember.user_id == user_id)
    return list(await session.scalars(select(Channel.id).where(
        or_(Channel.owner_id == user_id, Channel.id.in_(member)))))


def channel_dict(ch: Channel, pending: int, role: str) -> dict[str, Any]:
    return {
        "id": ch.id, "title": ch.title, "username": ch.username, "chat_type": ch.chat_type,
        "bot_is_admin": ch.bot_is_admin, "bot_can_invite": ch.bot_can_invite,
        "helper_is_admin": ch.helper_is_admin, "auto_approve": ch.auto_approve,
        "approve_budget": ch.approve_budget, "approved_count": ch.approved_count,
        "pending": pending, "last_scan_at": ch.last_scan_at, "scan_error": ch.scan_error,
        "scanning": ch.scan_requested and ch.helper_is_admin, "role": role,
    }


async def access(session: Session, user: User, channel_id: int, need: tuple[str, ...] = (),
                 lock: bool = False) -> tuple[Channel, str]:
    ch = await session.get(Channel, channel_id, with_for_update=lock)
    role = await svc.channel_role(session, user.id, ch) if ch and ch.owner_id else None
    if ch is None or role is None:
        raise HTTPException(404, "channel not found")
    if need and role not in need:
        raise HTTPException(403, "no rights")
    return ch, role


@r.get("/channels")
async def channels(user: CurrentUser, session: Session) -> list[dict]:
    ids = await visible_channel_ids(session, user.id)
    rows = list(await session.scalars(select(Channel).where(Channel.id.in_(ids)).order_by(Channel.added_at.desc())))
    roles = dict((await session.execute(select(ChannelMember.channel_id, ChannelMember.role)
                                        .where(ChannelMember.user_id == user.id))).all())
    counts = await svc.pending_counts(session, ids)
    return [channel_dict(c, counts.get(c.id, 0), "owner" if c.owner_id == user.id else roles.get(c.id, "viewer"))
            for c in rows]


@r.get("/channels/{channel_id}")
async def channel(channel_id: int, user: CurrentUser, session: Session) -> dict:
    ch, role = await access(session, user, channel_id)
    pending = (await svc.pending_counts(session, [ch.id])).get(ch.id, 0)
    recent = (await session.execute(
        select(JoinRequest.first_name, JoinRequest.username, JoinRequest.status, JoinRequest.source,
               JoinRequest.requested_at, JoinRequest.processed_at)
        .where(JoinRequest.channel_id == ch.id)
        .order_by(func.coalesce(JoinRequest.processed_at, JoinRequest.requested_at).desc())
        .limit(30)
    )).mappings().all()
    owner_limit = await session.scalar(select(User.limit_balance).where(User.id == ch.owner_id))
    return {**channel_dict(ch, pending, role), "owner_limit": owner_limit or 0, "recent": [dict(x) for x in recent]}


class ChannelPatch(BaseModel):
    auto_approve: bool


@r.patch("/channels/{channel_id}")
async def patch_channel(channel_id: int, body: ChannelPatch, user: CurrentUser, session: Session,
                        request: Request) -> dict:
    ch, _ = await access(session, user, channel_id, MANAGE, lock=True)
    if ch.auto_approve != body.auto_approve:
        ch.auto_approve = body.auto_approve
        svc.log_event(session, ch.id, "auto_on" if body.auto_approve else "auto_off", user.id)
    await session.commit()
    await request.app.state.redis.publish("zayavka:wake", str(ch.id))
    return {"ok": True}


class ApproveBody(BaseModel):
    count: int | None = Field(default=None, ge=1, le=10_000_000)  # None = all pending now


@r.post("/channels/{channel_id}/approve")
async def approve(channel_id: int, body: ApproveBody, user: CurrentUser, session: Session,
                  request: Request) -> dict:
    ch, _ = await access(session, user, channel_id, MANAGE, lock=True)
    pending = (await svc.pending_counts(session, [ch.id])).get(ch.id, 0)
    ch.approve_budget = pending if body.count is None else body.count
    svc.log_event(session, ch.id, "approve_order", user.id, ch.approve_budget)
    await session.commit()
    await request.app.state.redis.publish("zayavka:wake", str(ch.id))
    return {"approve_budget": ch.approve_budget}


@r.post("/channels/{channel_id}/stop")
async def stop(channel_id: int, user: CurrentUser, session: Session) -> dict:
    ch, _ = await access(session, user, channel_id, MANAGE, lock=True)
    if ch.approve_budget or ch.auto_approve:
        svc.log_event(session, ch.id, "stop", user.id)
    ch.approve_budget, ch.auto_approve = 0, False
    await session.commit()
    return {"ok": True}


@r.post("/channels/{channel_id}/refresh")
async def refresh(channel_id: int, user: CurrentUser, session: Session, request: Request) -> dict:
    ch, role = await access(session, user, channel_id)
    st = request.app.state
    if await st.redis.set(f"refresh:{ch.id}", "1", ex=20, nx=True):
        await svc.refresh_rights(st.bot, session, ch)
        ch.scan_requested = True
        await session.commit()
        await st.redis.publish("zayavka:scan", str(ch.id))
    pending = (await svc.pending_counts(session, [ch.id])).get(ch.id, 0)
    return channel_dict(ch, pending, role)


@r.delete("/channels/{channel_id}")
async def unlink(channel_id: int, user: CurrentUser, session: Session) -> dict:
    """Owner: unlink the channel. Helper admin: leave it."""
    ch, role = await access(session, user, channel_id, lock=True)
    if role == "owner":
        ch.owner_id, ch.auto_approve, ch.approve_budget = None, False, 0
        await svc.drop_members(session, ch.id)
    else:
        await session.execute(delete(ChannelMember).where(
            ChannelMember.channel_id == ch.id, ChannelMember.user_id == user.id))
        svc.log_event(session, ch.id, "member_left", user.id)
    await session.commit()
    return {"ok": True}


# ── Channel statistics & activity log ────────────────────────────────────


@r.get("/channels/{channel_id}/stats")
async def channel_stats(channel_id: int, user: CurrentUser, session: Session) -> dict:
    ch, _ = await access(session, user, channel_id)
    t0 = today_start() - timedelta(days=13)
    tz = settings.timezone

    async def per_day(col, *cond) -> dict[str, int]:  # noqa: ANN001
        day = cast(func.timezone(tz, col), Date)
        rows = await session.execute(select(day, func.count()).where(JoinRequest.channel_id == ch.id, col >= t0, *cond)
                                     .group_by(day))
        return {d.isoformat(): int(n) for d, n in rows.all()}

    approved = await per_day(JoinRequest.processed_at, JoinRequest.status == "approved")
    requests = await per_day(JoinRequest.requested_at)
    members = {d.isoformat(): m for d, m in (await session.execute(
        select(ChannelStat.day, ChannelStat.members).where(ChannelStat.channel_id == ch.id,
                                                           ChannelStat.day >= t0.date()))).all()}
    days = [(t0 + timedelta(days=i)).date().isoformat() for i in range(14)]
    series = [{"date": d, "approved": approved.get(d, 0), "requests": requests.get(d, 0),
               "members": members.get(d)} for d in days]
    known = [m for m in (x["members"] for x in series) if m is not None]
    return {"series": series, "members": known[-1] if known else None,
            "members_growth": known[-1] - known[0] if len(known) > 1 else 0,
            "approved_today": series[-1]["approved"], "requests_today": series[-1]["requests"]}


@r.get("/channels/{channel_id}/journal")
async def journal(channel_id: int, user: CurrentUser, session: Session, offset: int = 0) -> list[dict]:
    ch, _ = await access(session, user, channel_id)
    rows = (await session.execute(
        select(ChannelEvent, User.first_name, User.username)
        .outerjoin(User, User.id == ChannelEvent.actor_id)
        .where(ChannelEvent.channel_id == ch.id)
        .order_by(ChannelEvent.id.desc()).offset(max(offset, 0)).limit(50)
    )).all()
    return [{"id": e.id, "kind": e.kind, "count": e.count, "note": e.note, "actor": name,
             "actor_username": uname, "created_at": e.created_at, "updated_at": e.updated_at}
            for e, name, uname in rows]


# ── Helper admins of a channel (owner only) ──────────────────────────────

INVITE_TTL = 2 * 86400


@r.get("/channels/{channel_id}/members")
async def members(channel_id: int, user: CurrentUser, session: Session) -> list[dict]:
    ch, _ = await access(session, user, channel_id)
    rows = (await session.execute(
        select(ChannelMember, User).join(User, User.id == ChannelMember.user_id)
        .where(ChannelMember.channel_id == ch.id).order_by(ChannelMember.id)
    )).all()
    return [{"user_id": u.id, "first_name": u.first_name, "username": u.username, "role": m.role,
             "created_at": m.created_at} for m, u in rows]


class InviteBody(BaseModel):
    role: Literal["manager", "viewer"]


@r.post("/channels/{channel_id}/invite")
async def invite(channel_id: int, body: InviteBody, user: CurrentUser, session: Session, request: Request) -> dict:
    ch, _ = await access(session, user, channel_id, ("owner",))
    bot = bot_username(await svc.get_settings(session))
    token = secrets.token_urlsafe(12)
    await request.app.state.redis.set(f"cminv:{token}", json.dumps(
        {"channel_id": ch.id, "role": body.role, "by": user.id}), ex=INVITE_TTL)
    return {"link": f"https://t.me/{bot}?start=m{token}", "expires_in": INVITE_TTL}


@r.delete("/channels/{channel_id}/members/{member_id}")
async def remove_member(channel_id: int, member_id: int, user: CurrentUser, session: Session) -> dict:
    ch, _ = await access(session, user, channel_id, ("owner",))
    target = await session.get(User, member_id)
    res = await session.execute(delete(ChannelMember).where(
        ChannelMember.channel_id == ch.id, ChannelMember.user_id == member_id))
    if res.rowcount:
        svc.log_event(session, ch.id, "member_remove", user.id, note=target.first_name if target else str(member_id))
    await session.commit()
    return {"ok": True}


r.include_router(admin.router)
app.include_router(r)

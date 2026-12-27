"""Business logic shared by the bot, the API and the worker."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ChatMemberOwner
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import utcnow
from app.config import settings
from app.models import Channel, ChannelEvent, ChannelMember, JoinRequest, LimitTx, Setting, User

log = logging.getLogger(__name__)

# ── Settings (admin-editable, stored in DB) ──────────────────────────────

DEFAULTS: dict[str, Any] = {
    "referral_reward": 1000,  # limit given per invited friend
    "start_bonus": 100,  # limit given to every new user
    "guide_url": "",  # video guide (YouTube etc.)
    "support_url": "",  # admin contact
    # [{"id": -100…, "title": "…", "url": "https://t.me/…"}]
    "required_channels": [],
    # DM to everyone who sends a join request (Bot API allows it for 5 minutes).
    "greet_enabled": True,
    "greet_text": (
        "👋 Salom, {ism}!\n\n"
        "📣 <b>{kanal}</b> kanaliga qo'shilish so'rovingiz qabul qilindi.\n"
        "⏳ Admin tasdiqlashi bilan kanalga avtomatik qo'shilasiz.\n\n"
        "🤖 Sizning ham kanalingiz bormi? Bot kanalingizga kelgan zayavkalarni "
        "avtomatik qabul qilib beradi — bepul!"
    ),
    "greet_button": "🚀 Botni ishga tushirish",
}
PUBLIC_KEYS = set(DEFAULTS)
# Written by the processes themselves, not by admins.
INTERNAL_KEYS = {"bot_info", "helper_account"}


async def get_setting(session: AsyncSession, key: str) -> Any:
    value = await session.scalar(select(Setting.value).where(Setting.key == key))
    return DEFAULTS.get(key) if value is None else value


async def get_settings(session: AsyncSession) -> dict[str, Any]:
    rows = (await session.execute(select(Setting.key, Setting.value))).all()
    data = dict(DEFAULTS)
    data.update({k: v for k, v in rows})
    return data


async def set_setting(session: AsyncSession, key: str, value: Any) -> None:
    stmt = insert(Setting).values(key=key, value=value)
    await session.execute(stmt.on_conflict_do_update(index_elements=[Setting.key], set_={"value": value}))


# ── Roles ────────────────────────────────────────────────────────────────


def is_super(user: User) -> bool:
    """Super admins are fixed in ADMIN_IDS; they manage settings, limits and other admins."""
    return user.id in settings.admin_id_set


def is_admin(user: User) -> bool:
    return is_super(user) or user.role == "admin"


# ── Users & limits ───────────────────────────────────────────────────────


def guess_lang(code: str | None) -> str:
    code = (code or "").lower()
    if code.startswith(("ru", "kk", "ky", "be", "uk")):
        return "ru"
    if code.startswith("en"):
        return "en"
    return "uz"


async def credit(
    session: AsyncSession,
    user_id: int,
    delta: int,
    reason: str,
    *,
    ref_user_id: int | None = None,
    channel_id: int | None = None,
    note: str | None = None,
) -> None:
    """Change a user's limit (never below 0) and record it in the ledger."""
    await session.execute(
        update(User)
        .where(User.id == user_id)
        .values(limit_balance=func.greatest(User.limit_balance + delta, 0))
    )
    session.add(
        LimitTx(user_id=user_id, delta=delta, reason=reason, ref_user_id=ref_user_id,
                channel_id=channel_id, note=note)
    )


async def upsert_user(
    session: AsyncSession,
    tg_id: int,
    first_name: str,
    last_name: str | None = None,
    username: str | None = None,
    language_code: str | None = None,
    photo_url: str | None = None,
) -> tuple[User, bool]:
    """Create or refresh a user. New users get the start bonus. Commits."""
    user = await session.get(User, tg_id)
    if user is not None:
        user.first_name = first_name or user.first_name
        user.last_name, user.username = last_name, username
        if photo_url:
            user.photo_url = photo_url
        user.last_seen_at = utcnow()
        user.bot_blocked = False
        await session.commit()
        return user, False

    stmt = (
        insert(User)
        .values(id=tg_id, first_name=first_name or "", last_name=last_name, username=username,
                photo_url=photo_url, lang=guess_lang(language_code))
        .on_conflict_do_nothing(index_elements=[User.id])
        .returning(User.id)
    )
    created = (await session.execute(stmt)).scalar() is not None
    if created:
        bonus = int(await get_setting(session, "start_bonus") or 0)
        if bonus > 0:
            await credit(session, tg_id, bonus, "start_bonus")
    await session.commit()
    user = await session.get(User, tg_id, populate_existing=True)
    assert user is not None
    return user, created


async def pay_referral(session: AsyncSession, invited_id: int) -> tuple[int, int] | None:
    """Reward the inviter of `invited_id` once. Returns (inviter_id, amount) or None. Commits."""
    invited = await session.get(User, invited_id, with_for_update=True)
    if invited is None or invited.referral_paid or not invited.referred_by:
        await session.commit()  # release the lock (commit, not rollback: keeps objects loaded)
        return None
    reward = int(await get_setting(session, "referral_reward") or 0)
    invited.referral_paid = True
    inviter_id = invited.referred_by
    if reward > 0:
        await credit(session, inviter_id, reward, "referral", ref_user_id=invited_id)
    await session.commit()
    return inviter_id, reward


# ── Subscription gate ────────────────────────────────────────────────────


async def unjoined_channels(bot: Bot, redis: Any, user_id: int, channels: list[dict]) -> list[dict]:
    """Required channels the user has not joined yet. Positive results cached 10 min."""
    missing = []
    for ch in channels:
        key = f"sub:{ch['id']}:{user_id}"
        if redis is not None and await redis.get(key):
            continue
        try:
            member = await bot.get_chat_member(ch["id"], user_id)
            ok = member.status in ("member", "administrator", "creator", "restricted")
        except TelegramAPIError as exc:  # bot not admin there → don't lock users out
            log.warning("gate check failed for %s: %s", ch.get("id"), exc)
            ok = True
        if not ok and redis is not None:  # join-request channel: a sent request counts as subscribed
            ok = bool(await redis.get(f"subreq:{ch['id']}:{user_id}"))
        if ok:
            if redis is not None:
                await redis.set(key, "1", ex=600)
        else:
            missing.append(ch)
    return missing


SUBREQ_TTL = 30 * 86400


async def mark_gate_request(session: AsyncSession, redis: Any, chat_id: int, user_id: int) -> bool:
    """A join request to a required channel passes the gate. True if chat_id is a required channel."""
    required = await get_setting(session, "required_channels") or []
    if redis is None or not any(int(c.get("id", 0)) == chat_id for c in required):
        return False
    await redis.set(f"subreq:{chat_id}:{user_id}", "1", ex=SUBREQ_TTL)
    return True


# ── Channels ─────────────────────────────────────────────────────────────


async def refresh_rights(bot: Bot, session: AsyncSession, channel: Channel) -> None:
    """Re-read the admin list: is the bot (and the helper account) able to accept requests?"""
    helper = await get_setting(session, "helper_account") or {}
    helper_id = helper.get("id")
    try:
        admins = await bot.get_chat_administrators(channel.id)
    except TelegramAPIError as exc:
        log.info("channel %s: admins unavailable (%s)", channel.id, exc)
        channel.bot_is_admin = channel.bot_can_invite = channel.helper_is_admin = False
        return
    channel.bot_is_admin = channel.bot_can_invite = channel.helper_is_admin = False
    for a in admins:
        can = isinstance(a, ChatMemberOwner) or bool(getattr(a, "can_invite_users", False))
        if a.user.id == bot.id:
            channel.bot_is_admin, channel.bot_can_invite = True, can
        elif helper_id and a.user.id == helper_id:
            channel.helper_is_admin = can
            channel.scan_requested = channel.scan_requested or can


async def save_join_request(
    session: AsyncSession,
    channel_id: int,
    user_id: int,
    first_name: str | None,
    username: str | None,
    requested_at: datetime,
    *,
    source: str,
    scan_started: datetime | None = None,
) -> None:
    """Upsert a pending request (from a bot update or a helper scan)."""
    now = utcnow()
    stmt = insert(JoinRequest).values(
        channel_id=channel_id, user_id=user_id, first_name=first_name, username=username,
        status="pending", source=source, requested_at=requested_at, seen_at=now,
    )
    ex = stmt.excluded
    if source == "update":
        # A fresh request always re-opens the row (user may have left and asked again).
        set_ = {"status": "pending", "requested_at": ex.requested_at, "seen_at": now,
                "first_name": ex.first_name, "username": ex.username, "processed_at": None}
    else:
        # A scan only re-opens rows closed BEFORE the scan began (avoid undoing a
        # fresh approval that raced with the scan's page fetch).
        from sqlalchemy import case, or_

        reopen = (JoinRequest.status != "pending") & or_(
            JoinRequest.processed_at.is_(None), JoinRequest.processed_at < (scan_started or now)
        )
        set_ = {
            "seen_at": now,
            "status": case((reopen, "pending"), else_=JoinRequest.status),
            "first_name": func.coalesce(JoinRequest.first_name, ex.first_name),
            "username": func.coalesce(JoinRequest.username, ex.username),
        }
    await session.execute(stmt.on_conflict_do_update(index_elements=["channel_id", "user_id"], set_=set_))


async def pending_counts(session: AsyncSession, channel_ids: list[int]) -> dict[int, int]:
    if not channel_ids:
        return {}
    rows = await session.execute(
        select(JoinRequest.channel_id, func.count())
        .where(JoinRequest.channel_id.in_(channel_ids), JoinRequest.status == "pending")
        .group_by(JoinRequest.channel_id)
    )
    return {cid: n for cid, n in rows.all()}


# ── Channel access & activity log ────────────────────────────────────────


async def channel_role(session: AsyncSession, user_id: int, channel: Channel) -> str | None:
    """owner | manager | viewer | None."""
    if channel.owner_id == user_id:
        return "owner"
    return await session.scalar(select(ChannelMember.role).where(
        ChannelMember.channel_id == channel.id, ChannelMember.user_id == user_id))


async def drop_members(session: AsyncSession, channel_id: int) -> None:
    """Ownership changed or ended: helper admins of the old owner lose access."""
    from sqlalchemy import delete

    await session.execute(delete(ChannelMember).where(ChannelMember.channel_id == channel_id))


def log_event(session: AsyncSession, channel_id: int, kind: str, actor_id: int | None = None,
              count: int = 0, note: str | None = None) -> None:
    session.add(ChannelEvent(channel_id=channel_id, actor_id=actor_id, kind=kind, count=count,
                             note=(note or None) and note[:128]))


async def log_approved(session: AsyncSession, channel_id: int, n: int) -> None:
    """Bot approvals: add to the channel's latest 'approved' row if it is <10 min old."""
    from datetime import timedelta

    now = utcnow()
    last_id = await session.scalar(
        select(ChannelEvent.id).where(ChannelEvent.channel_id == channel_id, ChannelEvent.kind == "approved",
                                      ChannelEvent.updated_at > now - timedelta(minutes=10))
        .order_by(ChannelEvent.id.desc()).limit(1))
    if last_id is None:
        session.add(ChannelEvent(channel_id=channel_id, kind="approved", count=n, created_at=now, updated_at=now))
    else:
        await session.execute(update(ChannelEvent).where(ChannelEvent.id == last_id)
                              .values(count=ChannelEvent.count + n, updated_at=now))


def render_greet(template: str, name: str, channel: str) -> str:
    import html

    return template.replace("{ism}", html.escape(name or "")).replace("{kanal}", html.escape(channel or ""))

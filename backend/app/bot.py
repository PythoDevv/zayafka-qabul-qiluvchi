"""Telegram bot (aiogram, long polling): /start + referral, channel linking, join requests."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import time

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    ChatJoinRequest,
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)
from redis.asyncio import Redis
from sqlalchemy import select

from app import bot_admin, services as svc
from app.bot_texts import t
from app.config import settings
from app.db import SessionLocal
from app.models import Channel, ChannelMember, User

log = logging.getLogger("bot")
router = Router()
redis: Redis | None = None


def app_kb(lang: str, path: str = "") -> InlineKeyboardMarkup:
    url = settings.webapp_url.rstrip("/") + "/" + (f"#/{path}" if path else "")
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t("open_app", lang), web_app=WebAppInfo(url=url))]]
    )


def gate_kb(lang: str, channels: list[dict]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=f"📢 {c.get('title') or 'Kanal'}", url=c["url"])] for c in channels]
    rows.append([InlineKeyboardButton(text=t("check", lang), callback_data="gate")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def notify_referral(bot: Bot, invited: User, paid: tuple[int, int] | None) -> None:
    if not paid or paid[1] <= 0:
        return
    inviter_id, amount = paid
    async with SessionLocal() as s:
        inviter = await s.get(User, inviter_id)
    if inviter is None:
        return
    try:
        await bot.send_message(
            inviter_id,
            t("ref_paid", inviter.lang, name=html.escape(invited.first_name), amount=f"{amount:,}".replace(",", " ")),
        )
    except TelegramAPIError:
        pass


async def welcome_or_gate(bot: Bot, user: User, chat_id: int) -> None:
    async with SessionLocal() as s:
        conf = await svc.get_settings(s)
    missing = await svc.unjoined_channels(bot, redis, user.id, conf["required_channels"])
    if missing:
        await bot.send_message(chat_id, t("gate", user.lang), reply_markup=gate_kb(user.lang, missing))
        return
    async with SessionLocal() as s:
        paid = await svc.pay_referral(s, user.id)
    await notify_referral(bot, user, paid)
    reward = f"{int(conf['referral_reward']):,}".replace(",", " ")
    await bot.send_message(
        chat_id, t("welcome", user.lang, name=html.escape(user.first_name), reward=reward),
        reply_markup=app_kb(user.lang),
    )


@router.message(CommandStart(), F.chat.type == "private")
async def on_start(message: Message, command: CommandObject, bot: Bot) -> None:
    u = message.from_user
    assert u is not None
    async with SessionLocal() as s:
        user, created = await svc.upsert_user(s, u.id, u.first_name, u.last_name, u.username, u.language_code)
        arg = (command.args or "").strip()
        if created and arg.startswith("r") and arg[1:].isdigit():
            inviter_id = int(arg[1:])
            if inviter_id != u.id and await s.get(User, inviter_id) is not None:
                user.referred_by = inviter_id
                await s.commit()
    if user.is_blocked:
        return
    if arg.startswith("m") and len(arg) > 8:
        await accept_member_invite(bot, user, arg[1:])
    await welcome_or_gate(bot, user, message.chat.id)


async def accept_member_invite(bot: Bot, user: User, token: str) -> None:
    """/start m<token>: the channel owner's invite to become manager/viewer."""
    raw = await redis.getdel(f"cminv:{token}") if redis is not None else None
    if not raw:
        await _dm(bot, user.id, t("invite_bad", user.lang))
        return
    inv = json.loads(raw)
    async with SessionLocal() as s:
        ch = await s.get(Channel, inv["channel_id"])
        if ch is None or ch.owner_id != inv["by"]:  # unlinked / changed hands since
            await _dm(bot, user.id, t("invite_bad", user.lang))
            return
        if ch.owner_id == user.id:
            return
        m = await s.scalar(select(ChannelMember).where(ChannelMember.channel_id == ch.id,
                                                       ChannelMember.user_id == user.id))
        if m is None:
            s.add(ChannelMember(channel_id=ch.id, user_id=user.id, role=inv["role"], added_by=inv["by"]))
        else:
            m.role = inv["role"]
        svc.log_event(s, ch.id, f"member_{inv['role']}", inv["by"], note=user.first_name)
        owner = await s.get(User, ch.owner_id)
        await s.commit()
    title = html.escape(ch.title)
    await _dm(bot, user.id, t("member_joined", user.lang, title=title, role=t(f"role_{inv['role']}", user.lang)),
              app_kb(user.lang, f"channels/{ch.id}"))
    if owner:
        await _dm(bot, owner.id, t("member_added_owner", owner.lang, name=html.escape(user.first_name), title=title,
                                    role=t(f"role_{inv['role']}", owner.lang)))


@router.callback_query(F.data == "gate")
async def on_gate_check(cb: CallbackQuery, bot: Bot) -> None:
    async with SessionLocal() as s:
        user = await s.get(User, cb.from_user.id)
        conf = await svc.get_settings(s)
    if user is None:
        await cb.answer()
        return
    if await svc.unjoined_channels(bot, redis, user.id, conf["required_channels"]):
        await cb.answer(t("not_joined", user.lang), show_alert=True)
        return
    await cb.answer()
    if isinstance(cb.message, Message):
        try:
            await cb.message.delete()
        except TelegramAPIError:
            pass
    await welcome_or_gate(bot, user, cb.from_user.id)


@router.my_chat_member(F.chat.type == "private")
async def on_private_status(event: ChatMemberUpdated) -> None:
    blocked = event.new_chat_member.status == "kicked"
    async with SessionLocal() as s:
        user = await s.get(User, event.from_user.id)
        if user:
            user.bot_blocked = blocked
            await s.commit()


@router.my_chat_member(F.chat.type.in_({"channel", "supergroup"}))
async def on_bot_status(event: ChatMemberUpdated, bot: Bot) -> None:
    """The bot was added to / removed from a channel. Whoever did it becomes the owner."""
    chat, actor = event.chat, event.from_user
    is_admin = event.new_chat_member.status in ("administrator", "creator")
    async with SessionLocal() as s:
        channel = await s.get(Channel, chat.id)
        owner, _ = await svc.upsert_user(s, actor.id, actor.first_name, actor.last_name, actor.username, actor.language_code)
        lang = owner.lang
        if not is_admin:
            if channel is None:
                return
            channel.bot_is_admin = channel.bot_can_invite = False
            if channel.owner_id:
                svc.log_event(s, channel.id, "lost_rights", actor.id)
            await s.commit()
            if channel.owner_id:
                await _dm(bot, channel.owner_id, t("channel_removed", lang, title=html.escape(channel.title)))
            return
        taken = channel is not None and channel.owner_id not in (None, actor.id) and channel.bot_is_admin
        if channel is None:
            channel = Channel(id=chat.id)
            s.add(channel)
            await s.flush()
        if not taken:
            if channel.owner_id not in (None, actor.id):
                await svc.drop_members(s, channel.id)
            if channel.owner_id != actor.id or not channel.bot_is_admin:
                svc.log_event(s, channel.id, "linked", actor.id)
            channel.owner_id = actor.id
        channel.title, channel.username, channel.chat_type = chat.title or "", chat.username, chat.type
        channel.scan_requested = True
        await svc.refresh_rights(bot, s, channel)
        helper = (await svc.get_setting(s, "helper_account")) or {}
        await s.commit()
    title = html.escape(chat.title or "")
    if taken:
        await _dm(bot, actor.id, t("channel_taken", lang, title=title))
    elif not channel.bot_can_invite:
        await _dm(bot, actor.id, t("channel_no_rights", lang, title=title))
    else:
        text = t("channel_added", lang, title=title)
        if helper.get("username") and not channel.helper_is_admin:
            text += t("channel_helper", lang, helper="@" + helper["username"])
        await _dm(bot, actor.id, text, app_kb(lang, f"channels/{chat.id}"))


@router.chat_join_request()
async def on_join_request(req: ChatJoinRequest) -> None:
    async with SessionLocal() as s:
        await svc.mark_gate_request(s, redis, req.chat.id, req.from_user.id)
        await queue_greeting(s, req)
        if await s.get(Channel, req.chat.id) is None:
            return  # chat not linked to anyone
        await svc.save_join_request(
            s, req.chat.id, req.from_user.id, req.from_user.first_name, req.from_user.username,
            req.date, source="update",
        )
        await s.commit()
    if redis is not None:
        await redis.publish("zayavka:wake", str(req.chat.id))


_greet_cache: tuple[float, dict] = (0.0, {})


async def queue_greeting(session, req: ChatJoinRequest) -> None:  # noqa: ANN001
    """Hand the requester DM to the worker (rate-limited; must go out within 5 minutes)."""
    global _greet_cache
    if redis is None or not req.user_chat_id:
        return
    if time.monotonic() - _greet_cache[0] > 60:
        conf = await svc.get_settings(session)
        _greet_cache = (time.monotonic(), {k: conf[k] for k in ("greet_enabled", "greet_text", "greet_button")})
    if not _greet_cache[1].get("greet_enabled"):
        return
    item = {"chat_id": req.user_chat_id, "name": req.from_user.first_name, "channel": req.chat.title or "",
            "ts": time.time()}
    await redis.rpush("zayavka:greet", json.dumps(item))
    await redis.ltrim("zayavka:greet", -50_000, -1)


async def _dm(bot: Bot, user_id: int, text: str, kb: InlineKeyboardMarkup | None = None) -> None:
    try:
        await bot.send_message(user_id, text, reply_markup=kb)
    except TelegramAPIError:
        pass


async def main() -> None:
    global redis
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    redis = Redis.from_url(settings.redis_url)
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode="HTML"))
    me = await bot.get_me()
    async with SessionLocal() as s:
        await svc.set_setting(s, "bot_info", {"id": me.id, "username": me.username, "name": me.first_name})
        await s.commit()
    if settings.webapp_url:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="Ilova", web_app=WebAppInfo(url=settings.webapp_url))
        )
    dp = Dispatcher()
    dp.include_router(router)
    dp.include_router(bot_admin.router)
    log.info("bot @%s started", me.username)
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())

"""Background worker: approves queued join requests, scans old ones via the
helper account, sends admin broadcasts and requester greetings, and snapshots
channel member counts. Run exactly ONE instance."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.dialects.postgresql import insert
from redis.asyncio import Redis
from sqlalchemy import and_, exists, func, or_, select, update

from app import services as svc
from app.bot_texts import t
from app.config import settings
from app.db import SessionLocal, utcnow
from app.bot_admin import buttons_kb
from app.models import Broadcast, Channel, ChannelStat, JoinRequest, LimitTx, User

log = logging.getLogger("worker")

GONE_ERRORS = ("HIDE_REQUESTER_MISSING", "USER_ALREADY_PARTICIPANT", "USER_ID_INVALID",
               "INPUT_USER_DEACTIVATED", "USER_DEACTIVATED")
FAILED_ERRORS = ("USER_CHANNELS_TOO_MUCH", "CHANNELS_TOO_MUCH")
LOST_RIGHTS_ERRORS = ("CHAT_ADMIN_REQUIRED", "chat not found", "not enough rights", "CHANNEL_PRIVATE")


# ── Approver ─────────────────────────────────────────────────────────────


class Approver:
    def __init__(self, bot: Bot, redis: Redis) -> None:
        self.bot, self.redis = bot, redis
        self.wake = asyncio.Event()
        self.pause_until = 0.0  # global flood-wait

    async def channels_with_work(self) -> list[int]:
        pending = exists().where(JoinRequest.channel_id == Channel.id, JoinRequest.status == "pending")
        async with SessionLocal() as s:
            rows = await s.scalars(
                select(Channel.id)
                .join(User, User.id == Channel.owner_id)
                .where(
                    Channel.bot_is_admin, Channel.bot_can_invite, ~User.is_blocked,
                    User.limit_balance > 0,
                    or_(Channel.auto_approve, Channel.approve_budget > 0),
                    pending,
                )
            )
            return list(rows)

    async def run(self) -> None:
        while True:
            ids: list[int] = []
            try:
                ids = await self.channels_with_work()
                for cid in ids:
                    await self.process(cid)
                await self.notify_limit_out()
            except Exception:  # keep the loop alive
                log.exception("approver loop error")
            if not ids:
                self.wake.clear()
                try:
                    await asyncio.wait_for(self.wake.wait(), timeout=3)
                except asyncio.TimeoutError:
                    pass

    async def process(self, channel_id: int) -> None:
        loop = asyncio.get_running_loop()
        if loop.time() < self.pause_until:
            await asyncio.sleep(self.pause_until - loop.time())
        async with SessionLocal() as s:
            ch = await s.get(Channel, channel_id)
            owner = await s.get(User, ch.owner_id) if ch and ch.owner_id else None
            if ch is None or owner is None:
                return
            want = settings.approve_batch if ch.auto_approve else min(ch.approve_budget, settings.approve_batch)
            take = min(want, owner.limit_balance)
            if take <= 0:
                return
            reqs = (await s.execute(
                select(JoinRequest.id, JoinRequest.user_id)
                .where(JoinRequest.channel_id == channel_id, JoinRequest.status == "pending")
                .order_by(JoinRequest.requested_at)
                .limit(take)
            )).all()
        if not reqs:
            return

        sem = asyncio.Semaphore(settings.approve_concurrency)
        results: dict[int, str] = {}
        lost_rights = False

        async def one(req_id: int, user_id: int) -> None:
            nonlocal lost_rights
            async with sem:
                if lost_rights:
                    return
                try:
                    await self.bot.approve_chat_join_request(channel_id, user_id)
                    results[req_id] = "approved"
                except TelegramRetryAfter as exc:
                    self.pause_until = loop.time() + exc.retry_after + 1
                    log.warning("flood wait %ss", exc.retry_after)
                except TelegramForbiddenError:
                    lost_rights = True
                except TelegramBadRequest as exc:
                    msg = exc.message or ""
                    if any(e in msg for e in GONE_ERRORS):
                        results[req_id] = "gone"
                    elif any(e in msg for e in FAILED_ERRORS):
                        results[req_id] = "failed"
                    elif any(e.lower() in msg.lower() for e in LOST_RIGHTS_ERRORS):
                        lost_rights = True
                    else:
                        log.warning("approve %s/%s: %s", channel_id, user_id, msg)
                        results[req_id] = "failed"
                except Exception:
                    log.exception("approve %s/%s", channel_id, user_id)

        await asyncio.gather(*(one(r.id, r.user_id) for r in reqs))
        approved = [rid for rid, st in results.items() if st == "approved"]

        async with SessionLocal() as s:
            now = utcnow()
            for status in ("approved", "gone", "failed"):
                ids = [rid for rid, st in results.items() if st == status]
                if ids:
                    await s.execute(update(JoinRequest).where(JoinRequest.id.in_(ids))
                                    .values(status=status, processed_at=now))
            ch = await s.get(Channel, channel_id, with_for_update=True)
            n = len(approved)
            if ch is not None:
                if lost_rights:
                    ch.bot_is_admin = ch.bot_can_invite = False
                    svc.log_event(s, channel_id, "lost_rights")
                if n:
                    await svc.log_approved(s, channel_id, n)
                    ch.approved_count += n
                    if not ch.auto_approve:
                        ch.approve_budget = max(ch.approve_budget - n, 0)
                    await s.execute(update(User).where(User.id == ch.owner_id).values(
                        limit_balance=func.greatest(User.limit_balance - n, 0),
                        approved_total=User.approved_total + n))
                    s.add(LimitTx(user_id=ch.owner_id, delta=-n, reason="approve", channel_id=channel_id))
            await s.commit()
        if n:
            log.info("channel %s: approved %d", channel_id, n)

    async def notify_limit_out(self) -> None:
        """Tell owners (at most twice a day) that requests wait while their limit is 0."""
        async with SessionLocal() as s:
            rows = (await s.execute(
                select(User.id, User.lang, func.count(JoinRequest.id))
                .join(Channel, Channel.owner_id == User.id)
                .join(JoinRequest, and_(JoinRequest.channel_id == Channel.id, JoinRequest.status == "pending"))
                .where(User.limit_balance <= 0, ~User.bot_blocked, Channel.bot_is_admin,
                       or_(Channel.auto_approve, Channel.approve_budget > 0))
                .group_by(User.id, User.lang)
            )).all()
            if not rows:
                return
            reward = await svc.get_setting(s, "referral_reward")
        for uid, lang, cnt in rows:
            if not await self.redis.set(f"limitout:{uid}", "1", ex=12 * 3600, nx=True):
                continue
            try:
                await self.bot.send_message(uid, t("limit_out", lang, pending=cnt, reward=reward))
            except Exception:
                pass


async def wake_listener(redis: Redis, approver: Approver, scanner: "Scanner | None") -> None:
    pubsub = redis.pubsub()
    await pubsub.subscribe("zayavka:wake", "zayavka:scan")
    async for msg in pubsub.listen():
        if msg.get("type") != "message":
            continue
        if msg["channel"] == b"zayavka:scan" and scanner:
            scanner.wake.set()
        approver.wake.set()


# ── Helper account scanner (OLD requests) ────────────────────────────────


class Scanner:
    """Reads pending join requests with a user account (Bot API cannot list them)."""

    def __init__(self, bot: Bot) -> None:
        from telethon import TelegramClient
        from telethon.sessions import StringSession

        self.bot = bot
        self.client = TelegramClient(StringSession(settings.helper_session), settings.tg_api_id, settings.tg_api_hash)
        self.wake = asyncio.Event()

    async def start(self) -> None:
        await self.client.connect()
        if not await self.client.is_user_authorized():
            raise RuntimeError("HELPER_SESSION is not authorized — run python -m app.helper_login")
        me = await self.client.get_me()
        async with SessionLocal() as s:
            await svc.set_setting(s, "helper_account", {"id": me.id, "username": me.username, "name": me.first_name})
            await s.commit()
        await self.client.get_dialogs()  # fill the entity cache (access hashes)
        log.info("helper @%s ready", me.username)

    async def run(self) -> None:
        while True:
            try:
                await self.cycle()
            except Exception:
                log.exception("scanner cycle error")
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=60)
            except asyncio.TimeoutError:
                pass

    async def cycle(self) -> None:
        due = utcnow() - timedelta(minutes=settings.scan_interval_minutes)
        async with SessionLocal() as s:
            channels = list(await s.scalars(
                select(Channel).where(Channel.bot_is_admin, Channel.owner_id.is_not(None),
                                      or_(Channel.scan_requested, Channel.last_scan_at.is_(None),
                                          Channel.last_scan_at < due))
            ))
            for ch in channels:  # rights may have changed (helper added/removed)
                await svc.refresh_rights(self.bot, s, ch)
            await s.commit()
        for ch in channels:
            if ch.helper_is_admin:
                await self.scan(ch.id)
            else:
                async with SessionLocal() as s:
                    await s.execute(update(Channel).where(Channel.id == ch.id).values(
                        scan_requested=False, last_scan_at=utcnow(), scan_error="helper_not_admin"))
                    await s.commit()

    async def peer(self, channel_id: int):  # noqa: ANN201
        try:
            return await self.client.get_input_entity(channel_id)
        except ValueError:
            await self.client.get_dialogs()
            return await self.client.get_input_entity(channel_id)

    async def scan(self, channel_id: int) -> None:
        from telethon import errors, functions, types

        started = utcnow()
        total, error = 0, None
        try:
            peer = await self.peer(channel_id)
            offset_date, offset_user = None, types.InputUserEmpty()
            while True:
                try:
                    res = await self.client(functions.messages.GetChatInviteImportersRequest(
                        peer=peer, requested=True, offset_date=offset_date, offset_user=offset_user, limit=100))
                except errors.FloodWaitError as exc:
                    await asyncio.sleep(exc.seconds + 1)
                    continue
                if not res.importers:
                    break
                users = {u.id: u for u in res.users}
                async with SessionLocal() as s:
                    for imp in res.importers:
                        u = users.get(imp.user_id)
                        await svc.save_join_request(
                            s, channel_id, imp.user_id, getattr(u, "first_name", None),
                            getattr(u, "username", None), imp.date, source="scan", scan_started=started)
                    await s.commit()
                total += len(res.importers)
                last = res.importers[-1]
                lu = users.get(last.user_id)
                offset_date = last.date
                offset_user = types.InputUser(last.user_id, lu.access_hash) if lu and lu.access_hash else types.InputUserEmpty()
                if len(res.importers) < 100 or isinstance(offset_user, types.InputUserEmpty):
                    break
                await asyncio.sleep(0.7)
        except Exception as exc:  # keep partial results, but don't close missing rows
            error = type(exc).__name__
            log.warning("scan %s failed: %s", channel_id, exc)
        async with SessionLocal() as s:
            if error is None:
                # Pending rows the full scan didn't see were cancelled by the user.
                await s.execute(update(JoinRequest).where(
                    JoinRequest.channel_id == channel_id, JoinRequest.status == "pending",
                    JoinRequest.seen_at < started).values(status="gone", processed_at=utcnow()))
            await s.execute(update(Channel).where(Channel.id == channel_id).values(
                scan_requested=False, last_scan_at=utcnow(), scan_error=error))
            await s.commit()
        log.info("scan %s: %d pending found%s", channel_id, total, f" (error {error})" if error else "")


# ── Outgoing messages: one shared pace under Telegram's ~30 msg/s ──────────


class Pace:
    def __init__(self, per_sec: float) -> None:
        self.gap, self.next, self.lock = 1 / per_sec, 0.0, asyncio.Lock()

    async def wait(self) -> None:
        async with self.lock:
            now = time.monotonic()
            if self.next > now:
                await asyncio.sleep(self.next - now)
            self.next = max(now, self.next) + self.gap


pace = Pace(25)


# ── Requester greetings ──────────────────────────────────────────────────

GREET_MAX_AGE = 280  # Bot API lets us write to a requester for 5 minutes


async def greeter(bot: Bot, redis: Redis) -> None:
    conf: dict = {}
    conf_at = 0.0
    while True:
        try:
            item = await redis.blpop("zayavka:greet", timeout=5)
            if not item:
                continue
            g = json.loads(item[1])
            if time.time() - g["ts"] > GREET_MAX_AGE:
                continue
            if time.monotonic() - conf_at > 60:
                async with SessionLocal() as s:
                    conf = await svc.get_settings(s)
                    bot_name = (conf.get("bot_info") or {}).get("username") or ""
                conf_at = time.monotonic()
            if not conf.get("greet_enabled"):
                continue
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
                text=conf["greet_button"], url=f"https://t.me/{bot_name}?start=g")]]) if bot_name else None
            await pace.wait()
            try:
                await bot.send_message(g["chat_id"], svc.render_greet(conf["greet_text"], g["name"], g["channel"]),
                                       reply_markup=kb)
            except TelegramRetryAfter as exc:
                await asyncio.sleep(exc.retry_after + 1)
            except TelegramAPIError:
                pass
        except Exception:
            log.exception("greeter error")
            await asyncio.sleep(2)


# ── Channel member counts (daily snapshot, refreshed hourly) ─────────────


async def stats_loop(bot: Bot) -> None:
    while True:
        try:
            today = datetime.now(ZoneInfo(settings.timezone)).date()
            async with SessionLocal() as s:
                ids = list(await s.scalars(select(Channel.id).where(Channel.bot_is_admin, Channel.owner_id.is_not(None))))
            for cid in ids:
                try:
                    n = await bot.get_chat_member_count(cid)
                except TelegramRetryAfter as exc:
                    await asyncio.sleep(exc.retry_after + 1)
                    continue
                except TelegramAPIError:
                    continue
                async with SessionLocal() as s:
                    stmt = insert(ChannelStat).values(channel_id=cid, day=today, members=n)
                    await s.execute(stmt.on_conflict_do_update(index_elements=["channel_id", "day"],
                                                               set_={"members": n}))
                    await s.commit()
                await asyncio.sleep(0.2)
        except Exception:
            log.exception("stats loop error")
        await asyncio.sleep(3600)


# ── Broadcasts ───────────────────────────────────────────────────────────


async def broadcaster(bot: Bot) -> None:
    while True:
        try:
            async with SessionLocal() as s:
                b = await s.scalar(select(Broadcast).where(Broadcast.status.in_(("pending", "running")))
                                   .order_by(Broadcast.id).limit(1))
                if b and b.status == "pending":
                    b.status = "running"
                    b.total = await s.scalar(select(func.count()).select_from(User)
                                             .where(~User.bot_blocked, ~User.is_blocked)) or 0
                    await s.commit()
            if b is None:
                await asyncio.sleep(3)
                continue
            await send_broadcast(bot, b.id)
        except Exception:
            log.exception("broadcaster error")
            await asyncio.sleep(5)


def progress_text(b: Broadcast) -> str:
    done = b.sent + b.failed
    pct = int(done * 100 / b.total) if b.total else 100
    head = {"running": "⏳ Yuborilmoqda", "done": "✅ Yuborib bo'lindi", "stopped": "⏹ To'xtatildi"}.get(b.status, "⏳")
    return (f"📣 <b>Ommaviy xabar #{b.id}</b> — {head}\n\n"
            f"✅ Yetkazildi: <b>{b.sent}</b>\n❌ Yetmadi: <b>{b.failed}</b>\n"
            f"📊 {done} / {b.total} ({pct}%)")


async def show_progress(bot: Bot, b: Broadcast) -> None:
    if not (b.status_chat_id and b.status_msg_id):
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="⏹ To'xtatish", callback_data=f"bc:stop:{b.id}")]]) if b.status == "running" else None
    try:
        await bot.edit_message_text(progress_text(b), chat_id=b.status_chat_id, message_id=b.status_msg_id,
                                    reply_markup=kb)
    except TelegramAPIError:
        pass  # "message is not modified", deleted, …


async def deliver(bot: Bot, b: Broadcast, uid: int) -> None:
    if b.message_id is not None:
        await bot.copy_message(uid, b.from_chat_id, b.message_id, reply_markup=buttons_kb(b.buttons))
        return
    try:
        await bot.send_message(uid, b.text)
    except TelegramBadRequest as exc:
        if "parse" not in (exc.message or "").lower():
            raise
        await bot.send_message(uid, b.text, parse_mode=None)  # broken HTML → plain text


async def send_broadcast(bot: Bot, bid: int) -> None:
    last_shown = 0.0
    while True:
        async with SessionLocal() as s:
            b = await s.get(Broadcast, bid)
            assert b is not None
            if b.status != "running":  # stopped by an admin
                await show_progress(bot, b)
                return
            ids = list(await s.scalars(select(User.id).where(User.id > b.last_user_id, ~User.bot_blocked,
                                                             ~User.is_blocked).order_by(User.id).limit(50)))
        if time.monotonic() - last_shown > 3:
            await show_progress(bot, b)
            last_shown = time.monotonic()
        if not ids:
            async with SessionLocal() as s:
                await s.execute(update(Broadcast).where(Broadcast.id == bid, Broadcast.status == "running")
                                .values(status="done", finished_at=utcnow()))
                await s.commit()
                b = await s.get(Broadcast, bid)
            await show_progress(bot, b)  # type: ignore[arg-type]
            return
        sent = failed = 0
        blocked: list[int] = []
        for uid in ids:
            await pace.wait()
            try:
                await deliver(bot, b, uid)
                sent += 1
            except TelegramRetryAfter as exc:
                await asyncio.sleep(exc.retry_after + 1)
                try:
                    await deliver(bot, b, uid)
                    sent += 1
                except Exception:
                    failed += 1
            except TelegramForbiddenError:
                blocked.append(uid)
                failed += 1
            except Exception:
                failed += 1
        async with SessionLocal() as s:
            if blocked:
                await s.execute(update(User).where(User.id.in_(blocked)).values(bot_blocked=True))
            await s.execute(update(Broadcast).where(Broadcast.id == bid).values(
                sent=Broadcast.sent + sent, failed=Broadcast.failed + failed, last_user_id=ids[-1]))
            await s.commit()


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("telethon").setLevel(logging.WARNING)
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode="HTML"))
    redis = Redis.from_url(settings.redis_url)
    approver = Approver(bot, redis)
    scanner: Scanner | None = None
    if settings.helper_enabled:
        scanner = Scanner(bot)
        try:
            await scanner.start()
        except Exception:
            log.exception("helper account disabled")
            scanner = None
    else:
        log.warning("helper account not configured — only NEW requests are handled")
    tasks = [approver.run(), broadcaster(bot), greeter(bot, redis), stats_loop(bot),
             wake_listener(redis, approver, scanner)]
    if scanner:
        tasks.append(scanner.run())
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(main())

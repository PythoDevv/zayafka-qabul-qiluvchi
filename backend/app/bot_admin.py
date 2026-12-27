"""Admin side of the bot: /admin menu and the "📣 Ommaviy xabar" flow.

Like kitobxon: the admin sends ANY message (text, photo, video, file, a forwarded
channel post …), optionally adds URL buttons, sees a preview, and confirms. The
worker then copies that exact message to every user (copyMessage) and keeps a
live progress message with a stop button in the admin's chat.
"""

from __future__ import annotations

import re

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo
from sqlalchemy import func, select, update

from app import services as svc
from app.config import settings
from app.db import SessionLocal, utcnow
from app.models import Broadcast, User

router = Router()
MAX_BUTTONS = 8
URL_RE = re.compile(r"^(https?://|tg://)\S+$")


class Cast(StatesGroup):
    post = State()
    buttons = State()


async def _is_admin(user_id: int) -> bool:
    if user_id in settings.admin_id_set:
        return True
    async with SessionLocal() as s:
        u = await s.get(User, user_id)
    return bool(u and svc.is_admin(u) and not u.is_blocked)


def buttons_kb(buttons: list[list[dict]] | None) -> InlineKeyboardMarkup | None:
    if not buttons:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=b["text"], url=b["url"]) for b in row] for row in buttons])


def parse_buttons(text: str) -> list[list[dict]]:
    """Lines of `Matn - https://link`; several on one line separated by `|`."""
    rows: list[list[dict]] = []
    for line in text.strip().splitlines():
        row = []
        for part in line.split("|"):
            if not part.strip():
                continue
            label, sep, url = part.strip().rpartition(" - ")
            label, url = label.strip(), url.strip()
            if not sep or not label or not URL_RE.match(url) or len(label) > 64:
                raise ValueError(part.strip())
            row.append({"text": label, "url": url})
        if row:
            rows.append(row)
    if not rows or sum(len(r) for r in rows) > MAX_BUTTONS:
        raise ValueError(text[:40])
    return rows


def menu_kb() -> InlineKeyboardMarkup:
    url = settings.webapp_url.rstrip("/") + "/#/admin"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛠 Admin panel", web_app=WebAppInfo(url=url))],
        [InlineKeyboardButton(text="📣 Ommaviy xabar", callback_data="bc:new")],
    ])


def confirm_kb(has_buttons: bool) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Tugmalarni o'zgartirish" if has_buttons else "➕ Tugma qo'shish",
                              callback_data="bc:btn")],
        [InlineKeyboardButton(text="✅ Yuborish", callback_data="bc:send"),
         InlineKeyboardButton(text="❌ Bekor qilish", callback_data="bc:cancel")],
    ])


async def audience() -> int:
    async with SessionLocal() as s:
        return await s.scalar(select(func.count()).select_from(User).where(~User.bot_blocked, ~User.is_blocked)) or 0


@router.message(Command("admin"), F.chat.type == "private")
async def on_admin(message: Message, state: FSMContext) -> None:
    if not message.from_user or not await _is_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer("🛠 <b>Admin panel</b>", reply_markup=menu_kb())


@router.message(Command("cancel"), StateFilter(Cast.post, Cast.buttons))
async def on_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Bekor qilindi.", reply_markup=menu_kb())


@router.callback_query(F.data == "bc:new")
async def on_new(cb: CallbackQuery, state: FSMContext) -> None:
    if not await _is_admin(cb.from_user.id):
        return await cb.answer()
    await state.set_state(Cast.post)
    await cb.answer()
    await cb.message.answer(  # type: ignore[union-attr]
        "📣 Hammaga yuboriladigan xabarni yuboring: matn, rasm, video, fayl yoki kanaldan forward.\n\n"
        "Bekor qilish: /cancel")


@router.message(Cast.post, F.chat.type == "private")
async def on_post(message: Message, state: FSMContext, bot: Bot) -> None:
    await state.update_data(chat_id=message.chat.id, message_id=message.message_id, buttons=None)
    await state.set_state(None)
    await preview(bot, message.chat.id, await state.get_data())


async def preview(bot: Bot, chat_id: int, data: dict) -> None:
    try:
        await bot.copy_message(chat_id, data["chat_id"], data["message_id"], reply_markup=buttons_kb(data["buttons"]))
    except TelegramAPIError as exc:
        await bot.send_message(chat_id, f"⚠️ Bu xabarni nusxalab bo'lmaydi: {exc.message}")
        return
    await bot.send_message(
        chat_id, f"👆 Xabar shunday ko'rinadi.\n👥 Qabul qiluvchilar: <b>{await audience()}</b> ta",
        reply_markup=confirm_kb(bool(data["buttons"])))


@router.callback_query(F.data == "bc:btn")
async def on_btn(cb: CallbackQuery, state: FSMContext) -> None:
    if not await _is_admin(cb.from_user.id) or not (await state.get_data()).get("message_id"):
        return await cb.answer("Qaytadan boshlang: /admin", show_alert=True)
    await state.set_state(Cast.buttons)
    await cb.answer()
    await cb.message.answer(  # type: ignore[union-attr]
        "Tugmalarni yuboring — har qatorda bittadan:\n"
        "<code>Kanalga o'tish - https://t.me/kanal</code>\n\n"
        "Bir qatorga ikkitasi: <code>A - https://… | B - https://…</code>\n"
        f"Ko'pi bilan {MAX_BUTTONS} ta. Tugmasiz yuborish uchun: <code>-</code>")


@router.message(Cast.buttons, F.chat.type == "private", F.text)
async def on_buttons(message: Message, state: FSMContext, bot: Bot) -> None:
    text = message.text or ""
    if text.strip() == "-":
        buttons = None
    else:
        try:
            buttons = parse_buttons(text)
        except ValueError as exc:
            await message.answer(f"⚠️ Noto'g'ri qator: <code>{str(exc)[:60]}</code>\nNamuna: <code>Matn - https://…</code>")
            return
    await state.update_data(buttons=buttons)
    await state.set_state(None)
    await preview(bot, message.chat.id, await state.get_data())


@router.callback_query(F.data == "bc:cancel")
async def on_cancel_cb(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.answer("Bekor qilindi")
    try:
        await cb.message.edit_text("❌ Bekor qilindi.")  # type: ignore[union-attr]
    except TelegramAPIError:
        pass


@router.callback_query(F.data == "bc:send")
async def on_send(cb: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    if not await _is_admin(cb.from_user.id) or not data.get("message_id"):
        return await cb.answer("Qaytadan boshlang: /admin", show_alert=True)
    await state.clear()
    await cb.answer()
    status = await cb.message.edit_text("⏳ Navbatga qo'yildi…")  # type: ignore[union-attr]
    async with SessionLocal() as s:
        b = Broadcast(from_chat_id=data["chat_id"], message_id=data["message_id"], buttons=data["buttons"],
                      created_by=cb.from_user.id, status_chat_id=cb.message.chat.id,  # type: ignore[union-attr]
                      status_msg_id=status.message_id if isinstance(status, Message) else None)
        s.add(b)
        await s.commit()


@router.callback_query(F.data.startswith("bc:stop:"))
async def on_stop(cb: CallbackQuery) -> None:
    if not await _is_admin(cb.from_user.id):
        return await cb.answer()
    bid = int(cb.data.split(":")[2])  # type: ignore[union-attr]
    async with SessionLocal() as s:
        await s.execute(update(Broadcast).where(Broadcast.id == bid, Broadcast.status.in_(("pending", "running")))
                        .values(status="stopped", finished_at=utcnow()))
        await s.commit()
    await cb.answer("To'xtatildi")

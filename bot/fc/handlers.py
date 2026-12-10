"""/fc в чате и кнопки периодов: карточка меняется на месте, новых сообщений нет."""

import time

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import db
from bot.fc import logic, store
from bot.fc.texts import render
from bot.services.out import say
from bot.textutil import esc, mention

router = Router(name="fc")
_members: dict[int, tuple[float, int]] = {}


async def _member_count(bot: Bot, chat_id: int) -> int:
    hit = _members.get(chat_id)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    try:
        n = await bot.get_chat_member_count(chat_id)
    except Exception:
        n = hit[1] if hit else 0
    _members[chat_id] = (time.time(), n)
    return n


async def _who(chat_id: int, user_id: int) -> str:
    row = await db.get_user(chat_id, user_id)
    if row is None:
        return mention(user_id, f"ID {user_id}")
    return mention(user_id, f"@{row['username']}" if row["username"] else row["name"])


def keyboard(active: str) -> InlineKeyboardMarkup:
    def b(k: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=logic.PERIOD_BUTTON[k], callback_data=f"fc:{k}",
                                    style="primary" if k == active else None)
    return InlineKeyboardMarkup(inline_keyboard=[[b("h"), b("d")], [b("w"), b("a")]])


async def card(bot: Bot, chat_id: int, title: str, period: str) -> str:
    total, rows = await store.top(chat_id, logic.PERIODS[period])
    lines = []
    for i, (uid, n) in enumerate(rows):
        place = logic.MEDALS[i] if i < 3 else f"<b>{i + 1}.</b>"
        lines.append(f"{place} {await _who(chat_id, uid)} · <b>{n}</b>")
    return await render("fc_card", чат=esc(title), период=logic.PERIOD_TEXT[period], сообщений=total,
                        участников=await _member_count(bot, chat_id),
                        топ="\n".join(lines) or await render("fc_empty"))


async def show(message: Message, bot: Bot) -> None:
    await say(bot, message.chat.id, await card(bot, message.chat.id, message.chat.title or "", "a"),
              reply_to=message, markup=keyboard("a"))


@router.callback_query(F.data.startswith("fc:"))
async def on_period(cb: CallbackQuery, bot: Bot) -> None:
    period = cb.data[3:]
    if period not in logic.PERIODS or cb.message is None:
        return await cb.answer()
    chat = cb.message.chat
    try:
        await cb.message.edit_text(await card(bot, chat.id, chat.title or "", period), parse_mode="HTML",
                                   reply_markup=keyboard(period))
    except Exception as exc:
        if "not modified" not in str(exc):
            raise
    await cb.answer()

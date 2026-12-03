"""Профиль участника: /profile, «профиль», «мой профиль». Ответом на сообщение: профиль того человека.

Сначала короткая карточка («profile_short»), кнопка «▾ Подробнее» раскрывает полную («profile») на месте,
«▴ Свернуть» сворачивает. Обе меняются в ✉️ Тексты. Стикер профиля идёт первым, карточка отвечает на него.
Активность и предупреждения модератор знает сам, репутацию, ранг и монеты берёт у Бакси по API."""

import datetime
import logging
import time

from aiogram import Bot
from aiogram.types import User

from guard import config, db, out, perms

log = logging.getLogger(__name__)

NO_DATA = "—"


def num(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def date_text(ts: int) -> str:
    return datetime.datetime.fromtimestamp(ts, config.TZ).strftime("%d.%m.%Y") if ts else "неизвестно"


def last_active_text(ts: int) -> str:
    if not ts:
        return "давно"
    if time.time() - ts < 120:
        return "только что"
    dt = datetime.datetime.fromtimestamp(ts, config.TZ)
    today = datetime.datetime.now(config.TZ).date()
    if dt.date() == today:
        return f"сегодня в {dt:%H:%M}"
    if dt.date() == today - datetime.timedelta(days=1):
        return f"вчера в {dt:%H:%M}"
    return dt.strftime("%d.%m.%Y %H:%M")


async def status(bot: Bot, chat_id: int, user_id: int) -> str:
    """Роль в чате: Создатель, Администратор, Модератор (права в боте) или Участник; плюс Топ."""
    m = await perms.member(bot, chat_id, user_id)
    if m is not None and m.status == "creator":
        text = "Создатель"
    elif m is not None and m.status == "administrator":
        text = "Администратор"
    elif await db.rights_of(chat_id, user_id):
        text = "Модератор"
    else:
        text = "Участник"
    try:
        from guard.games import tops
        if await tops.is_top(chat_id, user_id):
            text += " · Топ"
    except Exception:
        pass
    return text


async def values(bot: Bot, chat: dict, user: User) -> dict:
    chat_id = chat["chat_id"]
    member = await db.get_member(chat_id, user.id) or {}
    warns = await db.count_warns(chat_id, user.id, chat["warn_ttl_days"])
    baxi_data = None
    from guard.modules import baxi
    if baxi.configured():
        baxi_data = await baxi._get(f"/v1/chat/{chat_id}/user/{user.id}")
    debt = "нет"
    try:
        from guard.games import debts
        debt = await debts.summary(chat_id, user.id) or "нет"
    except Exception:
        pass
    name = out.full_name(user)
    return {
        "mention": out.mention(user.id, name),
        "name": out.display(user.id, name),
        "username": f"@{out.esc(user.username)}" if user.username else "нет",
        "user_id": f"<code>{user.id}</code>",
        "status": await status(bot, chat_id, user.id),
        "join_date": date_text(member.get("joined_at") or member.get("first_seen") or 0),
        "messages": num(member.get("msg_count", 0)),
        "messages_24h": num(await db.messages_24h(chat_id, user.id)),
        "last_active": last_active_text(member.get("last_seen", 0)),
        "reputation": str(baxi_data["reputation"]) if baxi_data else NO_DATA,
        "rank": baxi_data["rank"] if baxi_data else NO_DATA,
        "achievements": "пока нет",
        "warnings": f"{warns}/{chat['warn_limit']}" if warns else "нет",
        "balance": f"{num(baxi_data['coins'])} 🪙" if baxi_data else NO_DATA,
        "debt": debt,
    }


def toggle(user_id: int, full: bool):
    from guard.ui import btn, kb
    return kb(btn("▴ Свернуть", f"pfc:s:{user_id}") if full else btn("▾ Подробнее", f"pfc:f:{user_id}"))


async def send(bot: Bot, chat: dict, user: User, reply_to=None):
    """Стикер человека (если купил), следом короткая карточка ответом на стикер."""
    from guard import texts
    from guard.modules import nicks
    thread = out.thread_of(reply_to) if reply_to else None
    sticker = await nicks.sticker_of(user.id)
    if sticker:
        try:
            reply_to = await bot.send_sticker(chat["chat_id"], sticker, message_thread_id=thread,
                                              reply_to_message_id=reply_to.message_id if reply_to else None)
        except Exception as exc:
            log.info("Стикер профиля %s не отправился: %s", user.id, exc)
    return await texts.send(bot, chat, "profile_short", reply_to=reply_to, ttl=0, thread=thread,
                            extra=toggle(user.id, False), **await values(bot, chat, user))


async def switch(bot: Bot, chat: dict, message, user_id: int, full: bool) -> None:
    """Раскрыть или свернуть карточку на месте."""
    from aiogram.exceptions import TelegramBadRequest

    from guard import texts
    m = await perms.member(bot, chat["chat_id"], user_id)
    if m is None:
        return
    key = "profile" if full else "profile_short"
    vals = await values(bot, chat, m.user)
    t = await texts.template(chat["chat_id"], key)
    html = texts.fill(t.html, vals)
    markup = texts.markup(t, vals, toggle(user_id, full))
    try:
        if message.caption is not None:
            await message.edit_caption(caption=html[:texts.MAX_CAPTION], reply_markup=markup)
        else:
            await message.edit_text(html, reply_markup=markup, link_preview_options=out.NO_PREVIEW)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            raise

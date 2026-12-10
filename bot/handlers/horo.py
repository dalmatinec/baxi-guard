"""Гороскоп в чате: «гороскоп», «бакси гороскоп», /horo. Нет дня рождения: просим дату и ждём ответ 5 минут.
Логика: bot/services/horo.py."""

import logging

from aiogram import Bot, F, Router
from aiogram.types import Message

from bot import db
from bot.middlewares import GROUPS
from bot.services import horo
from bot.services.out import say
from bot.textutil import full_name, human_date, mention

log = logging.getLogger(__name__)
router = Router(name="horo")


def _cmd(message: Message, chat_row=None) -> bool:
    return chat_row is not None and horo.is_command(message.text or "", chat_row["bot_name"])


def _date_reply(message: Message, chat_row=None) -> dict | bool:
    if chat_row is None or not message.from_user or not horo.waiting(message.chat.id, message.from_user.id):
        return False
    mmdd = horo.parse_date(message.text or "")
    return {"mmdd": mmdd} if mmdd else False


async def _send(bot: Bot, chat_row, message: Message, mmdd: str) -> None:
    user = message.from_user
    name = full_name(user.first_name, user.last_name)
    ready = await db.horoscope_get(user.id, horo.today())
    if ready is not None:
        return await say(bot, message.chat.id, "🔮 Гороскоп на сегодня у тебя уже был, звёзды два раза не "
                                               "говорят. Новый завтра", reply_to=message)
    html = await horo.make(chat_row, user.id, name, mention(user.id, name), mmdd)
    await say(bot, message.chat.id, html, reply_to=message)


@router.message(F.chat.type.in_(GROUPS), F.text, _cmd)
async def on_horo(message: Message, bot: Bot, chat_row) -> None:
    user = message.from_user
    try:
        if await db.horoscope_get(user.id, horo.today()) is not None:
            return await say(bot, message.chat.id, "🔮 Гороскоп на сегодня у тебя уже был, звёзды два раза не "
                                                   "говорят. Новый завтра", reply_to=message)
        mmdd = await db.birthday_any(message.chat.id, user.id)
        if not mmdd:
            horo.ask(message.chat.id, user.id)
            return await say(bot, message.chat.id, "🔮 Сначала напиши дату рождения, чтобы я знал твой знак\n"
                                                   "Например: 12.05 или 12.05.1998", reply_to=message)
        await _send(bot, chat_row, message, mmdd)
    except Exception:
        log.exception("Гороскоп в чате %s", message.chat.id)


@router.message(F.chat.type.in_(GROUPS), F.text, _date_reply)
async def on_date(message: Message, bot: Bot, chat_row, mmdd: str) -> None:
    user = message.from_user
    horo.done_asking(message.chat.id, user.id)
    try:
        await db.set_birthday(message.chat.id, user.id, mmdd)
        sign, icon = horo.sign_of(mmdd)
        await say(bot, message.chat.id, f"✅ Записал: {human_date(mmdd)}, ты {icon} {sign}", reply_to=message)
        await _send(bot, chat_row, message, mmdd)
    except Exception:
        log.exception("Гороскоп: дата в чате %s", message.chat.id)

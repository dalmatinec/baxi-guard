"""Кого наказать. Порядок: @username или ID после команды, иначе ответ на сообщение,
иначе упоминание по имени без юзернейма (имя-ссылка)."""

from dataclasses import dataclass

from aiogram import Bot
from aiogram.types import Message

from bot.middlewares import real_reply
from bot.moderation import rights, store
from bot.textutil import full_name


@dataclass
class Target:
    user_id: int
    name: str
    username: str = ""
    message: Message | None = None   # сообщение цели, если ответили на него


@dataclass
class Miss:
    key: str          # какой текст ошибки показать: mod_err_who или mod_err_notfound
    query: str = ""


def _from_user(u, message: Message | None = None) -> Target:
    return Target(u.id, full_name(u.first_name, u.last_name, u.username), u.username or "", message)


async def resolve(bot: Bot, message: Message, token: str) -> Target | Miss:
    chat_id = message.chat.id
    if token.startswith("@"):
        row = await store.find_by_username(chat_id, token)
        if row is None:
            return Miss("mod_err_notfound", token)
        return Target(row["user_id"], row["name"] or row["username"], row["username"])
    if token.isdigit():
        uid = int(token)
        name = await store.name_of(chat_id, uid)
        if not name:
            m = await rights.member(bot, chat_id, uid)
            name = full_name(m.user.first_name, m.user.last_name, m.user.username) if m else f"ID {uid}"
        return Target(uid, name)
    rt = real_reply(message)
    if rt is not None and rt.from_user and not rt.sender_chat:
        return _from_user(rt.from_user, rt)
    for ent in message.entities or []:
        if ent.type == "text_mention" and ent.user:
            return _from_user(ent.user)
    return Miss("mod_err_who")

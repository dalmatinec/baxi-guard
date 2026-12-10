"""Кто что может. Права админа и самого бота спрашиваем у Telegram и держим минуту, чтобы не долбить API."""

import time

from aiogram import Bot
from aiogram.types import Message

from bot import config

RESTRICT, DELETE, PIN, INVITE = "can_restrict_members", "can_delete_messages", "can_pin_messages", "can_invite_users"
NAMES = {RESTRICT: "блокировка участников", DELETE: "удаление сообщений", PIN: "закрепление сообщений",
         INVITE: "приглашение по ссылке"}
TTL = 60
_cache: dict[tuple[int, int], tuple[float, object]] = {}


async def member(bot: Bot, chat_id: int, user_id: int):
    key = (chat_id, user_id)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    try:
        m = await bot.get_chat_member(chat_id, user_id)
    except Exception:
        m = None
    _cache[key] = (time.time(), m)
    return m


def forget(chat_id: int, user_id: int) -> None:
    _cache.pop((chat_id, user_id), None)


def _has(m, right: str | None) -> bool:
    if m is None:
        return False
    if m.status == "creator":
        return True
    if m.status != "administrator":
        return False
    return right is None or bool(getattr(m, right, False))


def is_owner(user_id: int) -> bool:
    return user_id in config.OWNER_IDS


async def is_admin(bot: Bot, message: Message) -> bool:
    """Любой админ чата (с правами или без), анонимный админ или владелец бота."""
    if message.sender_chat and message.sender_chat.id == message.chat.id:
        return True
    u = message.from_user
    if not u:
        return False
    return is_owner(u.id) or _has(await member(bot, message.chat.id, u.id), None)


async def user_can(bot: Bot, chat_id: int, user_id: int, right: str | None) -> bool:
    if is_owner(user_id):
        return True
    return _has(await member(bot, chat_id, user_id), right)


async def message_can(bot: Bot, message: Message, right: str | None) -> bool:
    if message.sender_chat and message.sender_chat.id == message.chat.id:
        return True   # анонимный админ пишет от имени группы: права не видны, доверяем
    u = message.from_user
    return bool(u) and await user_can(bot, message.chat.id, u.id, right)


async def bot_can(bot: Bot, chat_id: int, right: str) -> bool:
    return _has(await member(bot, chat_id, bot.id), right)


async def is_chat_admin(bot: Bot, chat_id: int, user_id: int) -> bool:
    m = await member(bot, chat_id, user_id)
    return m is not None and m.status in ("administrator", "creator")
